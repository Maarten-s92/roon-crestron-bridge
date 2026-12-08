using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text.RegularExpressions;
using System.Threading;
using Crestron.DeviceDrivers.EntityModel;
using Crestron.DeviceDrivers.EntityModel.Data;
using Crestron.DeviceDrivers.SDK;
using Crestron.DeviceDrivers.SDK.EntityModel;
using Crestron.DeviceDrivers.SDK.EntityModel.Attributes;

namespace RoonZoneVolume
{
    // Volume device for ONE room, modelled on Ultamation's BluOS Sink: add one per room, enter the IP of that
    // room's Roon media player (the emulated MMS) and connect the MMS audio output to the "From Roon" input.
    // Volume, mute and standby go over HTTP to the Roon bridge, which knows the zone from the IP it is called on.
    public sealed class ZoneVolumeEntity : ReflectedAttributeDriverEntity
    {
        private const string InputNode = "roon-input-node";
        private const string OutputNode = "speaker-output-node";
        private static readonly ContentAttribute[] Audio = { ContentAttribute.Audio, ContentAttribute.StereoAudio };

        private readonly IComponentLogger _logger;
        private double _volume;
        private DateTime _volumeHoldUntil = DateTime.MinValue;   // ignore volume feedback while the user is changing it
        private bool _muted;
        private DevicePowerState _power = DevicePowerState.On;

        private readonly AutoResetEvent _wake = new AutoResetEvent(false);
        private readonly object _sync = new object();
        private readonly IDictionary<string, MediaNode> _nodes;
        private readonly IDictionary<string, MediaConnector> _connectors;
        private readonly IDictionary<string, AvailableRoute> _availableRoutes;
        private readonly IDictionary<string, ActiveRoute> _activeRoutes;

        private Thread _thread;
        private volatile bool _running;
        private string _baseUrl;
        private bool _online;
        private int _failures;
        // pending commands, newest wins
        private int? _pendingVolume;
        private bool? _pendingMute;
        private bool? _pendingPower;

        public ZoneVolumeEntity(DriverControllerCreationArgs args, DriverImplementationResources resources)
            : base(DriverController.RootControllerId)
        {
            _logger = resources.Logger.GetComponentLogger(LoggingConstants.ComponentTypeOther, "RoonZoneVolume");
            DataDrivenConfigurationControllerArgs cfg =
                DataDrivenConfigurationControllerArgs.FromResources(args, resources, ControllerId);
            ConfigurationController = new DelegateDataDrivenConfigurationController(cfg, ApplyConfiguration, null, null);


            _nodes = new Dictionary<string, MediaNode>
            {
                { InputNode, new MediaNode(null, "From Roon", Audio, null, false, null) },
                { OutputNode, new MediaNode(null, "Speakers", Audio, null, false, null) },
            };
            _connectors = new Dictionary<string, MediaConnector>
            {
                { "roon-input", new MediaConnector("From Roon", InputNode, null, Audio, null, ConnectorType.AnalogAudio, null, null) },
                // No output connector: like the BluOS Sink, the zone itself is the room's speakers ("Room Audio").
            };
            _availableRoutes = new Dictionary<string, AvailableRoute>
            {
                { OutputNode, new AvailableRoute(new[] { InputNode }, new string[0], true) },
            };
            _activeRoutes = new Dictionary<string, ActiveRoute>
            {
                { OutputNode, new ActiveRoute(InputNode, null) },
            };
        }

        internal DataDrivenConfigurationController ConfigurationController { get; private set; }

        [EntityProperty(Id = "mediaDevice:nodes")]
        public IDictionary<string, MediaNode> Nodes
        {
            get { return _nodes; }
        }

        [EntityProperty(Id = "mediaDevice:connectors")]
        public IDictionary<string, MediaConnector> Connectors
        {
            get { return _connectors; }
        }

        [EntityProperty(Id = "mediaDevice:availableRoutes")]
        public IDictionary<string, AvailableRoute> AvailableRoutes
        {
            get { return _availableRoutes; }
        }

        [EntityProperty(Id = "mediaDevice:activeRoutes")]
        public IDictionary<string, ActiveRoute> ActiveRoutes
        {
            get { return _activeRoutes; }
        }

        [EntityProperty(Id = "onlineIndicator:isOnline")]
        public bool IsOnline
        {
            get { return _online; }
        }

        [EntityProperty(Id = "readyIndicator:isReady")]
        public bool IsReady
        {
            get { return _online; }
        }

        [EntityProperty(Id = "deviceInformation:manufacturer")]
        public string Manufacturer
        {
            get { return "Roon"; }
        }

        [EntityProperty(Id = "deviceInformation:model")]
        public string Model
        {
            get { return "Zone Volume"; }
        }

        [EntityProperty(Id = "deviceInformation:serialNumber")]
        public string SerialNumber
        {
            get { return ""; }
        }

        [EntityProperty(Id = "deviceInformation:uxCategory")]
        public string UxCategory
        {
            get { return "AV Receiver"; }
        }

        // Only one fixed route exists; accept and ignore.
        [EntityCommand(Id = "mediaDevice:route")]
        public void Route([EntityParameter] IDictionary<string, ActiveRoute> routes)
        {
        }

        public override void Dispose()
        {
            _running = false;
            _wake.Set();
            base.Dispose();
        }

        // ------------------------------------------------------------------ zone (this room's speakers)

        [EntityProperty(Id = "audioLevel:isMuted")]
        public bool IsMuted
        {
            get { return _muted; }
        }

        [EntityProperty(Id = "devicePower:state")]
        public DevicePowerState? Power
        {
            get { return _power; }
        }

        // Crestron Home creates the "Room Audio" output for a zone whose speaker suitability reads exactly
        // "primary" or "priority" (lower case), so send the literal text.
        [EntityProperty(Id = "mediaContentContext:speaker")]
        public string Speaker
        {
            get { return "primary"; }
        }

        [EntityProperty(Id = "audioLevel:relative", RangeMinimum = 0, RangeMaximum = 1,
            RelativeRangeProperty = "audioLevel:relativeRange")]
        public double Volume
        {
            get { return _volume; }
        }

        [EntityProperty(Id = "audioLevel:relativeRange")]
        public DriverEntityValueRelativeRange VolumeRange
        {
            get { return new DriverEntityValueRelativeRange(0.01); }
        }

        [EntityCommand(Id = "audioLevel:setRelative")]
        public void SetVolume(
            [EntityParameter(RangeMinimum = 0, RangeMaximum = 1, RelativeRangeProperty = "audioLevel:relativeRange")]
            double value)
        {
            if (double.IsNaN(value) || value < 0 || value > 1)
            {
                return;
            }
            // show the new level at once; the bridge confirms on the next poll
            SetVolumeField(value);
            QueueVolume((int)Math.Round(value * 100));
        }

        [EntityCommand(Id = "audioLevel:mute")]
        public void Mute()
        {
            QueueMute(true);
        }

        [EntityCommand(Id = "audioLevel:unmute")]
        public void Unmute()
        {
            QueueMute(false);
        }

        [EntityCommand(Id = "devicePower:on")]
        public void PowerOn()
        {
            QueuePower(true);
        }

        [EntityCommand(Id = "devicePower:off")]
        public void PowerOff()
        {
            QueuePower(false);
        }

        private void UpdateZone(bool online, bool hasVolume, int volumePercent, bool muted, bool standby)
        {
            if (!online)
            {
                return;
            }
            using (PropertyChangeTracker.StartBatchedUpdate(false))
            {
                bool hold;
                lock (_sync)
                {
                    hold = _pendingVolume.HasValue || DateTime.UtcNow < _volumeHoldUntil;
                }
                if (hasVolume && !hold)
                {
                    SetVolumeField(volumePercent / 100.0);
                }
                if (muted != _muted)
                {
                    _muted = muted;
                    NotifyPropertyChanged("audioLevel:isMuted", new DriverEntityValue(muted));
                }
                DevicePowerState power = standby ? DevicePowerState.Off : DevicePowerState.On;
                if (power != _power)
                {
                    _power = power;
                    NotifyPropertyChanged("devicePower:state", CreateValueForObject((DevicePowerState?)power));
                }
            }
        }

        private void SetVolumeField(double value)
        {
            if (Math.Abs(value - _volume) < 0.001)
            {
                return;
            }
            _volume = value;
            NotifyPropertyChanged("audioLevel:relative", new DriverEntityValue(value));
        }

        // ------------------------------------------------------------------ commands from the zone

        internal void QueueVolume(int percent)
        {
            lock (_sync)
            {
                _pendingVolume = percent;
                _volumeHoldUntil = DateTime.UtcNow.AddSeconds(2);
            }
            _wake.Set();
        }

        internal void QueueMute(bool mute)
        {
            lock (_sync)
            {
                _pendingMute = mute;
            }
            _wake.Set();
        }

        internal void QueuePower(bool on)
        {
            lock (_sync)
            {
                _pendingPower = on;
            }
            _wake.Set();
        }

        // ------------------------------------------------------------------ configuration

        private ConfigurationItemErrors ApplyConfiguration(
            DataDrivenConfigurationController.ApplyConfigurationAction action, string stepId,
            IDictionary<string, DriverEntityValue?> values)
        {
            try
            {
                if (action == DataDrivenConfigurationController.ApplyConfigurationAction.ClearValues)
                {
                    return null;
                }
                DriverEntityValue? value;
                string host = null;
                int port = 5005;
                if (values.TryGetValue("_Host_", out value) && value.HasValue)
                {
                    value.Value.TryGetValue(out host);
                }
                if (values.TryGetValue("_Port_", out value) && value.HasValue)
                {
                    long p;
                    double d;
                    if (value.Value.TryGetValue(out p) && p > 0 && p < 65536)
                    {
                        port = (int)p;
                    }
                    else if (value.Value.TryGetValue(out d) && d > 0 && d < 65536)
                    {
                        port = (int)d;
                    }
                }
                if (string.IsNullOrEmpty(host))
                {
                    return null;
                }
                _baseUrl = "http://" + host.Trim() + ":" + port.ToString(CultureInfo.InvariantCulture) + "/zone/";
                _logger.Info("{0}", "Roon zone at " + _baseUrl);
                if (_thread == null)
                {
                    _running = true;
                    _thread = new Thread(Run) { IsBackground = true, Name = "RoonZoneVolume" };
                    _thread.Start();
                }
                _wake.Set();
            }
            catch (Exception ex)
            {
                _logger.Exception(ex, "{0}", "Applying configuration failed.");
            }
            return null;
        }

        // ------------------------------------------------------------------ bridge communication

        private void Run()
        {
            while (_running)
            {
                try
                {
                    string request = TakeCommand();
                    string json = Get(request ?? "status");
                    if (json != null)
                    {
                        _failures = 0;
                        Apply(json);
                    }
                    else if (++_failures >= 3)
                    {
                        SetOnline(false);
                    }
                    if (request != null)
                    {
                        continue; // more commands may be waiting; the reply already carried fresh status
                    }
                }
                catch (Exception ex)
                {
                    _logger.Exception(ex, "{0}", "Zone poll failed.");
                }
                _wake.WaitOne(_online ? 2000 : 5000);
            }
        }

        private string TakeCommand()
        {
            lock (_sync)
            {
                if (_pendingPower.HasValue)
                {
                    string r = "power?on=" + (_pendingPower.Value ? "1" : "0");
                    _pendingPower = null;
                    return r;
                }
                if (_pendingVolume.HasValue)
                {
                    string r = "volume?v=" + _pendingVolume.Value.ToString(CultureInfo.InvariantCulture);
                    _pendingVolume = null;
                    return r;
                }
                if (_pendingMute.HasValue)
                {
                    string r = "mute?on=" + (_pendingMute.Value ? "1" : "0");
                    _pendingMute = null;
                    return r;
                }
            }
            return null;
        }

        private string Get(string path)
        {
            string url = _baseUrl;
            return url == null ? null : SimpleHttp.Get(url + path, 3000);
        }

        private void Apply(string json)
        {
            bool online = Bool(json, "online");
            SetOnline(online);
            UpdateZone(online, Bool(json, "hasVolume"), Int(json, "volume"), Bool(json, "muted"), Bool(json, "standby"));
        }

        private void SetOnline(bool online)
        {
            if (online == _online)
            {
                return;
            }
            _online = online;
            NotifyPropertyChanged("onlineIndicator:isOnline", new DriverEntityValue(online));
            NotifyPropertyChanged("readyIndicator:isReady", new DriverEntityValue(online));
        }

        private static bool Bool(string json, string key)
        {
            Match m = Regex.Match(json, "\"" + key + "\"\\s*:\\s*(true|false)");
            return m.Success && m.Groups[1].Value == "true";
        }

        private static int Int(string json, string key)
        {
            Match m = Regex.Match(json, "\"" + key + "\"\\s*:\\s*(-?\\d+)");
            int v;
            return m.Success && int.TryParse(m.Groups[1].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out v) ? v : 0;
        }
    }
}
