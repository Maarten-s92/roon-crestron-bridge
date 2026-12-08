using Crestron.RAD.Common.Interfaces;
using Crestron.RAD.Common.Transports;
using Crestron.RAD.DeviceTypes.AudioVideoSwitcher;
using Crestron.SimplSharp;

namespace RoonAvSwitcher
{
    // Roon Matrix as a classic AV Switcher (vibecoded proof of concept, not supported by Roon or Crestron).
    // The classic driver type defines inputs and outputs as ordered lists in the embedded JSON, so Crestron Home
    // shows them as Player 1..8 / Output 1..8 in that order. The transport is a TCP connection to the Roon bridge
    // (only used for the online state); routes go to the bridge zone API over HTTP.
    public class RoonAvSwitcherIp : AAudioVideoSwitcher, ITcp
    {
        public void Initialize(IPAddress ipAddress, int port)
        {
            var tcpTransport = new TcpTransport
            {
                EnableAutoReconnect = EnableAutoReconnect,
                EnableLogging = InternalEnableLogging,
                CustomLogger = InternalCustomLogger,
                EnableRxDebug = InternalEnableRxDebug,
                EnableTxDebug = InternalEnableTxDebug
            };
            tcpTransport.Initialize(ipAddress, port);
            ConnectionTransport = tcpTransport;

            var protocol = new RoonAvSwitcherProtocol(ConnectionTransport, Id, port)
            {
                EnableLogging = InternalEnableLogging,
                CustomLogger = InternalCustomLogger
            };
            AudioVideoSwitcherProtocol = protocol;
            AudioVideoSwitcherProtocol.RxOut += SendRxOut;
            AudioVideoSwitcherProtocol.Initialize(AudioVideoSwitcherData);
        }
    }
}
