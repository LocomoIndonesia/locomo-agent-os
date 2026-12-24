using System;
using System.IO;
using System.Text.Json;

namespace LocomoVoice.Services
{
    public class GatewayConfig
    {
        public string HttpUrl { get; set; } = "http://localhost:8100";
        public string WsUrl { get; set; } = "ws://localhost:8100/voice/stream";
        public string TasksWsUrl { get; set; } = "ws://localhost:8100/ws/tasks";
    }

    public class VoiceSettingsConfig
    {
        public string WakeWord { get; set; } = "Hey, Locomo";
        public bool AutoListen { get; set; } = true;
        public int InitialSilenceTimeoutSeconds { get; set; } = 8;
        public double PostSpeechSilenceSeconds { get; set; } = 1.2;
    }

    public class AppConfig
    {
        public string Environment { get; set; } = "Development";
        public GatewayConfig Gateway { get; set; } = new();
        public VoiceSettingsConfig VoiceSettings { get; set; } = new();

        public static AppConfig Load()
        {
            var config = new AppConfig();

#if DEBUG
            // In DEBUG build: Default to Development (Port 8100)
            config.Environment = "Development";
            config.Gateway.HttpUrl = "http://localhost:8100";
            config.Gateway.WsUrl = "ws://localhost:8100/voice/stream";
            config.Gateway.TasksWsUrl = "ws://localhost:8100/ws/tasks";
            var configFile = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "appsettings.Development.json");
#else
            // In RELEASE / PUBLISH build: Default to Production (Port 8000)
            config.Environment = "Production";
            config.Gateway.HttpUrl = "http://localhost:8000";
            config.Gateway.WsUrl = "ws://localhost:8000/voice/stream";
            config.Gateway.TasksWsUrl = "ws://localhost:8000/ws/tasks";
            var configFile = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "appsettings.json");
#endif

            if (File.Exists(configFile))
            {
                try
                {
                    var json = File.ReadAllText(configFile);
                    var parsed = JsonSerializer.Deserialize<AppConfig>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
                    if (parsed != null)
                    {
                        return parsed;
                    }
                }
                catch (Exception ex)
                {
                    System.Diagnostics.Debug.WriteLine($"[AppConfig] Gagal mem-parsing config ({configFile}): {ex.Message}");
                }
            }

            return config;
        }
    }
}
