using System;
using System.Globalization;
using System.Net.Sockets;
using System.Text;

namespace RoonZoneVolume
{
    // Minimal HTTP/1.0 GET over a raw socket with hard timeouts. HttpWebRequest on the processor (Mono) can hang
    // forever on a connection the server dropped (e.g. during a bridge restart) and then blocks every later request
    // to that host through the per-host connection limit. A fresh socket per call cannot get stuck that way.
    internal static class SimpleHttp
    {
        // Returns the response body for a 200 reply, null on any error or timeout.
        internal static string Get(string url, int timeoutMs)
        {
            Socket socket = null;
            try
            {
                var uri = new Uri(url);
                socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
                socket.ReceiveTimeout = timeoutMs;
                socket.SendTimeout = timeoutMs;
                IAsyncResult connect = socket.BeginConnect(uri.Host, uri.Port, null, null);
                if (!connect.AsyncWaitHandle.WaitOne(timeoutMs) || !socket.Connected)
                {
                    return null;
                }
                socket.EndConnect(connect);
                string request = "GET " + uri.PathAndQuery + " HTTP/1.0\r\nHost: " + uri.Host + "\r\nConnection: close\r\n\r\n";
                socket.Send(Encoding.ASCII.GetBytes(request));
                var response = new StringBuilder();
                var buffer = new byte[4096];
                DateTime deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
                int n;
                while ((n = socket.Receive(buffer)) > 0)
                {
                    response.Append(Encoding.UTF8.GetString(buffer, 0, n));
                    if (DateTime.UtcNow > deadline || response.Length > 65536)
                    {
                        return null;
                    }
                }
                string text = response.ToString();
                int headerEnd = text.IndexOf("\r\n\r\n", StringComparison.Ordinal);
                if (headerEnd < 0 || !text.StartsWith("HTTP/", StringComparison.Ordinal))
                {
                    return null;
                }
                string[] status = text.Substring(0, text.IndexOf("\r\n", StringComparison.Ordinal)).Split(' ');
                int code;
                if (status.Length < 2 || !int.TryParse(status[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out code) || code != 200)
                {
                    return null;
                }
                return text.Substring(headerEnd + 4);
            }
            catch (Exception)
            {
                return null;
            }
            finally
            {
                if (socket != null)
                {
                    try
                    {
                        socket.Close();
                    }
                    catch (Exception)
                    {
                    }
                }
            }
        }
    }
}
