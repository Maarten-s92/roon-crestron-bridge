using System;
using System.Collections.Generic;
using System.Globalization;
using System.Net;
using System.Threading;
using Crestron.RAD.Common.Interfaces;
using Crestron.RAD.Common.Transports;
using Crestron.RAD.DeviceTypes.AudioVideoSwitcher;
using Crestron.RAD.DeviceTypes.AudioVideoSwitcher.Extender;

namespace RoonAvSwitcher
{
    // Routing input "Player X" to "Output Y" asks the bridge (on the IP of player Y) to group player Y with player
    // X in Roon; routing Output Y to its own player (or to nothing) ungroups it. Volume, mute and power stay with
    // the room's "Roon Zone Volume" device. A route the bridge does not accept is kept and retried.
    public class RoonAvSwitcherProtocol : AAudioVideoSwitcherProtocol
    {
        internal const int ChannelCount = 8;
        private readonly int _port;
        private readonly string[] _players = new string[ChannelCount];          // player IP per number, null = none
        private readonly string[] _pendingInput = new string[ChannelCount];     // per output: input id, "" = none
        private readonly bool[] _pending = new bool[ChannelCount];
        private readonly int[] _attempts = new int[ChannelCount];
        private readonly object _sync = new object();
        private readonly AutoResetEvent _wake = new AutoResetEvent(false);
        private Thread _thread;

        public RoonAvSwitcherProtocol(ISerialTransport transport, byte id, int port)
            : base(transport, id)
        {
            _port = port > 0 ? port : 5005;
        }

        public override void SetUserAttribute(string attributeId, string attributeValue)
        {
            int n = Number(attributeId, "PLAYER", "_IP");
            if (n == 0)
            {
                base.SetUserAttribute(attributeId, attributeValue);
                return;
            }
            string value = attributeValue == null ? "" : attributeValue.Trim();
            IPAddress parsed;
            lock (_sync)
            {
                _players[n - 1] = value.Length > 0 && IPAddress.TryParse(value, out parsed) ? value : null;
            }
            Log("Player " + n + " = " + (value.Length > 0 ? value : "-"));
        }

        public override void RouteAudioInput(string inputId, string outputId)
        {
            int output = Number(outputId, "output", "");
            if (output == 0)
            {
                Log("Ignoring route to unknown output " + outputId);
                return;
            }
            lock (_sync)
            {
                _pendingInput[output - 1] = inputId ?? "";
                _pending[output - 1] = true;
                _attempts[output - 1] = 0;
            }
            Log("Route " + (inputId ?? "none") + " -> " + outputId);
            EnsureThread();
            _wake.Set();
        }

        public override void RouteVideoInput(string inputId, string outputId)
        {
            // audio only
        }

        // ------------------------------------------------------------------ worker

        private void EnsureThread()
        {
            if (_thread != null)
            {
                return;
            }
            _thread = new Thread(Run) { IsBackground = true, Name = "RoonAvSwitcher" };
            _thread.Start();
        }

        private void Run()
        {
            while (true)
            {
                bool retrySoon = false;
                try
                {
                    retrySoon = SendPending();
                }
                catch (Exception ex)
                {
                    Log("Route loop failed: " + ex.Message);
                }
                _wake.WaitOne(retrySoon ? 2000 : 10000);
            }
        }

        // Sends every pending route. True when one should be retried soon.
        private bool SendPending()
        {
            bool retrySoon = false;
            for (int i = 0; i < ChannelCount; i++)
            {
                string inputId;
                string target;
                string source;
                lock (_sync)
                {
                    if (!_pending[i])
                    {
                        continue;
                    }
                    inputId = _pendingInput[i];
                    target = _players[i];
                    int input = Number(inputId, "input", "");
                    source = input > 0 ? _players[input - 1] : null;
                }
                bool ok = true;
                if (target != null)
                {
                    string with = source == null || source == target ? "" : source;
                    string url = "http://" + target + ":" + _port.ToString(CultureInfo.InvariantCulture) + "/zone/group?with=" + with;
                    ok = SimpleHttp.Get(url, 3000) != null;
                    Log("Output " + (i + 1) + " (" + target + "): " + (with.Length == 0 ? "own player" : "group with " + with) + (ok ? "" : " FAILED"));
                }
                lock (_sync)
                {
                    if (_pendingInput[i] != inputId)
                    {
                        retrySoon = true;   // a newer route arrived meanwhile
                        continue;
                    }
                    if (ok)
                    {
                        _pending[i] = false;
                        _attempts[i] = 0;
                    }
                    else if (++_attempts[i] < 5)
                    {
                        retrySoon = true;
                    }
                }
                if (ok)
                {
                    Confirm(i + 1, inputId);
                }
            }
            return retrySoon;
        }

        // Route feedback: Crestron Home only treats a route as done once the output reports its new source.
        private void Confirm(int output, string inputId)
        {
            AudioVideoExtender outputExtender = GetExtenderById("output" + output.ToString(CultureInfo.InvariantCulture));
            if (outputExtender == null)
            {
                return;
            }
            AudioVideoExtender inputExtender = string.IsNullOrEmpty(inputId) ? null : GetExtenderById(inputId);
            outputExtender.AudioSourceExtenderId = inputExtender == null ? null : inputExtender.Id;
        }

        // ------------------------------------------------------------------ helpers

        // "PLAYER3_IP" -> 3, "output5" -> 5; 0 when it does not match.
        private static int Number(string id, string prefix, string suffix)
        {
            if (id == null || !id.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
                || (suffix.Length > 0 && !id.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)))
            {
                return 0;
            }
            string digits = id.Substring(prefix.Length, id.Length - prefix.Length - suffix.Length);
            int n;
            return int.TryParse(digits, NumberStyles.Integer, CultureInfo.InvariantCulture, out n) && n >= 1 && n <= ChannelCount ? n : 0;
        }

        private void Log(string message)
        {
            if (EnableLogging)
            {
                base.Log(message);
            }
        }
    }
}
