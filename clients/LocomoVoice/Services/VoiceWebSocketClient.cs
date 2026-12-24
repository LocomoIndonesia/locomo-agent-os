using System;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Extensions.Logging;

namespace LocomoVoice.Services
{
    public class AudioChunkMeta
    {
        public int Seq { get; set; }
        public string Sentence { get; set; } = "";
        public string Format { get; set; } = "mp3";
    }

    public class TelemetryMetrics
    {
        public double AudioDurationSeconds { get; set; }
        public double SttLatencySeconds { get; set; }
        public double LlmLatencySeconds { get; set; }
        public double TtsFirstChunkSeconds { get; set; }
        public double TotalTurnSeconds { get; set; }
        public string SttModel { get; set; } = "";
        public string LlmProvider { get; set; } = "";
        public string LlmModel { get; set; } = "";
        public string TtsEngine { get; set; } = "";
    }

    public class VoiceWebSocketClient : IDisposable
    {
        private ClientWebSocket? _webSocket;
        private CancellationTokenSource? _cts;
        private string _serverUri;
        private readonly string _projectCode;
        private readonly string _agentId;
        private bool _isDisposed = false;

        public string ServerUri
        {
            get => _serverUri;
            set => _serverUri = value;
        }

        public bool IsConnected => _webSocket != null && _webSocket.State == WebSocketState.Open;

        public event Action<string>? StateChanged; // "idle", "listening", "transcribing", "thinking", "speaking"
        public event Action<string, double>? TranscriptionReceived;
        public event Action<byte[], string, string, int>? AudioChunkReceived; // bytes, format, sentence, seq
        public event Action<string>? TurnCompleted;
        public event Action<TelemetryMetrics>? TelemetryReceived;
        public event Action<string>? ErrorOccurred;
        public event Action<bool>? ConnectionStatusChanged;
        public event Action<string, string>? UiRenderRequested; // payload, renderer_type

        private readonly ILogger<VoiceWebSocketClient>? _logger;

        public VoiceWebSocketClient(AppConfig config, ILogger<VoiceWebSocketClient>? logger = null, string projectCode = "locomo-factory", string agentId = "locomo-voice")
        {
            _serverUri = config.Gateway.WsUrl;
            _logger = logger;
            _projectCode = projectCode;
            _agentId = agentId;
        }

        public async Task ConnectAsync()
        {
            try
            {
                if (IsConnected) return;

                _logger?.LogInformation("[VoiceWS] Menghubungkan ke WebSocket Gateway: {Uri}", _serverUri);
                _cts?.Cancel();
                _cts = new CancellationTokenSource();
                _webSocket?.Dispose();
                _webSocket = new ClientWebSocket();

                await _webSocket.ConnectAsync(new Uri(_serverUri), _cts.Token);
                _logger?.LogInformation("[VoiceWS] Berhasil terkoneksi ke {Uri}", _serverUri);
                ConnectionStatusChanged?.Invoke(true);

                var initPayload = new
                {
                    type = "init",
                    project_code = _projectCode,
                    agent_id = _agentId
                };
                await SendTextAsync(JsonSerializer.Serialize(initPayload));

                _ = Task.Run(() => ReceiveLoopAsync(_cts.Token));
            }
            catch (Exception ex)
            {
                _logger?.LogError(ex, "[VoiceWS] Gagal terhubung ke Gateway ({Uri})", _serverUri);
                ConnectionStatusChanged?.Invoke(false);
                ErrorOccurred?.Invoke($"Gagal terhubung ke Gateway: {ex.Message}");
                ScheduleReconnect();
            }
        }

        public async Task SendAudioChunkAsync(byte[] buffer, int offset, int count)
        {
            if (!IsConnected)
            {
                await ConnectAsync();
            }
            if (!IsConnected) return;
            
            try
            {
                var segment = new ArraySegment<byte>(buffer, offset, count);
                await _webSocket!.SendAsync(segment, WebSocketMessageType.Binary, true, CancellationToken.None);
            }
            catch (Exception ex)
            {
                ErrorOccurred?.Invoke($"Gagal kirim audio: {ex.Message}");
            }
        }

        public async Task SendEndOfSpeechAsync()
        {
            if (!IsConnected) return;
            var payload = new { type = "end_of_speech" };
            await SendTextAsync(JsonSerializer.Serialize(payload));
        }

        public async Task SendCancelAsync()
        {
            if (!IsConnected) return;
            var payload = new { type = "cancel" };
            await SendTextAsync(JsonSerializer.Serialize(payload));
        }

        public async Task SendTextPromptAsync(string text)
        {
            if (!IsConnected) return;
            var payload = new { type = "text_prompt", text = text };
            await SendTextAsync(JsonSerializer.Serialize(payload));
        }

        private async Task SendTextAsync(string jsonMessage)
        {
            if (!IsConnected) return;
            var bytes = Encoding.UTF8.GetBytes(jsonMessage);
            await _webSocket!.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, CancellationToken.None);
        }

        private async Task ReceiveLoopAsync(CancellationToken ct)
        {
            var buffer = new byte[64 * 1024];
            var currentMeta = new AudioChunkMeta { Seq = 1, Format = "mp3", Sentence = "" };

            while (!ct.IsCancellationRequested && IsConnected)
            {
                try
                {
                    using var ms = new MemoryStream();
                    WebSocketReceiveResult result;
                    do
                    {
                        result = await _webSocket!.ReceiveAsync(new ArraySegment<byte>(buffer), ct);
                        if (result.MessageType == WebSocketMessageType.Close)
                        {
                            await _webSocket.CloseAsync(WebSocketCloseStatus.NormalClosure, "Closing", CancellationToken.None);
                            ConnectionStatusChanged?.Invoke(false);
                            ScheduleReconnect();
                            return;
                        }
                        ms.Write(buffer, 0, result.Count);
                    } while (!result.EndOfMessage);

                    var data = ms.ToArray();

                    if (result.MessageType == WebSocketMessageType.Binary)
                    {
                        // Pass metadata kalimat bersama binary audio
                        AudioChunkReceived?.Invoke(data, currentMeta.Format, currentMeta.Sentence, currentMeta.Seq);
                    }
                    else if (result.MessageType == WebSocketMessageType.Text)
                    {
                        var text = Encoding.UTF8.GetString(data);
                        HandleTextMessage(text, ref currentMeta);
                    }
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    ConnectionStatusChanged?.Invoke(false);
                    ErrorOccurred?.Invoke($"Koneksi terputus: {ex.Message}");
                    ScheduleReconnect();
                    break;
                }
            }
        }

        private void ScheduleReconnect()
        {
            if (_isDisposed) return;
            _ = Task.Run(async () =>
            {
                await Task.Delay(3000);
                if (!_isDisposed && !IsConnected)
                {
                    await ConnectAsync();
                }
            });
        }

        private void HandleTextMessage(string text, ref AudioChunkMeta currentMeta)
        {
            try
            {
                using var doc = JsonDocument.Parse(text);
                var root = doc.RootElement;
                if (!root.TryGetProperty("type", out var typeProp)) return;

                var type = typeProp.GetString();

                switch (type)
                {
                    case "status":
                        if (root.TryGetProperty("state", out var stateProp))
                        {
                            StateChanged?.Invoke(stateProp.GetString() ?? "idle");
                        }
                        break;

                    case "transcription":
                        var transcribedText = root.TryGetProperty("text", out var tProp) ? tProp.GetString() ?? "" : "";
                        var conf = root.TryGetProperty("confidence", out var cProp) ? cProp.GetDouble() : 1.0;
                        TranscriptionReceived?.Invoke(transcribedText, conf);
                        break;

                    case "audio_chunk_meta":
                        currentMeta = new AudioChunkMeta
                        {
                            Seq = root.TryGetProperty("seq", out var sProp) ? sProp.GetInt32() : 1,
                            Sentence = root.TryGetProperty("sentence", out var stProp) ? stProp.GetString() ?? "" : "",
                            Format = root.TryGetProperty("format", out var fProp) ? fProp.GetString() ?? "mp3" : "mp3"
                        };
                        break;

                    case "turn_complete":
                        var fullText = root.TryGetProperty("full_text", out var ftProp) ? ftProp.GetString() ?? "" : "";
                        TurnCompleted?.Invoke(fullText);
                        break;

                    case "telemetry":
                        if (root.TryGetProperty("metrics", out var mObj))
                        {
                            var metrics = new TelemetryMetrics
                            {
                                AudioDurationSeconds = mObj.TryGetProperty("audio_duration_seconds", out var ad) ? ad.GetDouble() : 0,
                                SttLatencySeconds = mObj.TryGetProperty("stt_latency_seconds", out var st) ? st.GetDouble() : 0,
                                LlmLatencySeconds = mObj.TryGetProperty("llm_latency_seconds", out var lt) ? lt.GetDouble() : 0,
                                TtsFirstChunkSeconds = mObj.TryGetProperty("tts_first_chunk_seconds", out var tt) ? tt.GetDouble() : 0,
                                TotalTurnSeconds = mObj.TryGetProperty("total_turn_seconds", out var tot) ? tot.GetDouble() : 0,
                                SttModel = mObj.TryGetProperty("stt_model", out var sm) ? sm.GetString() ?? "" : "",
                                LlmProvider = mObj.TryGetProperty("llm_provider", out var lp) ? lp.GetString() ?? "" : "",
                                LlmModel = mObj.TryGetProperty("llm_model", out var lm) ? lm.GetString() ?? "" : "",
                                TtsEngine = mObj.TryGetProperty("tts_engine", out var te) ? te.GetString() ?? "" : ""
                            };
                            TelemetryReceived?.Invoke(metrics);
                        }
                        break;

                    case "error":
                        var errMsg = root.TryGetProperty("message", out var mProp) ? mProp.GetString() ?? "" : "Unknown server error";
                        ErrorOccurred?.Invoke(errMsg);
                        break;
                    
                    case "render_ui":
                        var payload = root.TryGetProperty("payload", out var plProp) ? plProp.GetRawText() : ""; 
                        var renderer = root.TryGetProperty("renderer", out var renProp) ? renProp.GetString() ?? "adaptive_card" : "adaptive_card";
                        if (plProp.ValueKind == JsonValueKind.String)
                        {
                            payload = plProp.GetString() ?? ""; // in case it was sent as a stringified json or url
                        }
                        UiRenderRequested?.Invoke(payload, renderer);
                        break;
                }
            }
            catch (Exception ex)
            {
                System.Diagnostics.Debug.WriteLine($"Error parse WS message: {ex.Message}");
            }
        }

        public void Dispose()
        {
            _isDisposed = true;
            _cts?.Cancel();
            _webSocket?.Dispose();
        }
    }
}
