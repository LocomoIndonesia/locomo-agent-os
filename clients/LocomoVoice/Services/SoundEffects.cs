using System;
using System.IO;
using System.Threading.Tasks;
using NAudio.Wave;
using NAudio.Wave.SampleProviders;

namespace LocomoVoice.Services
{
    public static class SoundEffects
    {
        /// <summary>
        /// Memutar earcon "Start Listening" (nada lembut berfrekuensi naik 500Hz -> 800Hz)
        /// </summary>
        public static void PlayStartChime()
        {
            Task.Run(() =>
            {
                try
                {
                    var format = WaveFormat.CreateIeeeFloatWaveFormat(44100, 1);
                    var sig1 = new SignalGenerator(44100, 1)
                    {
                        Gain = 0.12,
                        Frequency = 520,
                        Type = SignalGeneratorType.Sin
                    }.Take(TimeSpan.FromMilliseconds(70));

                    var sig2 = new SignalGenerator(44100, 1)
                    {
                        Gain = 0.15,
                        Frequency = 780,
                        Type = SignalGeneratorType.Sin
                    }.Take(TimeSpan.FromMilliseconds(90));

                    var mixed = sig1.FollowedBy(sig2);

                    using var waveOut = new WaveOutEvent();
                    waveOut.Init(mixed);
                    waveOut.Play();
                    while (waveOut.PlaybackState == PlaybackState.Playing)
                    {
                        System.Threading.Thread.Sleep(20);
                    }
                }
                catch { }
            });
        }

        /// <summary>
        /// Memutar earcon "Stop Listening / Sent" (nada lembut konfirmasi 800Hz -> 600Hz)
        /// </summary>
        public static void PlayStopChime()
        {
            Task.Run(() =>
            {
                try
                {
                    var sig1 = new SignalGenerator(44100, 1)
                    {
                        Gain = 0.15,
                        Frequency = 750,
                        Type = SignalGeneratorType.Sin
                    }.Take(TimeSpan.FromMilliseconds(70));

                    var sig2 = new SignalGenerator(44100, 1)
                    {
                        Gain = 0.12,
                        Frequency = 520,
                        Type = SignalGeneratorType.Sin
                    }.Take(TimeSpan.FromMilliseconds(100));

                    var mixed = sig1.FollowedBy(sig2);

                    using var waveOut = new WaveOutEvent();
                    waveOut.Init(mixed);
                    waveOut.Play();
                    while (waveOut.PlaybackState == PlaybackState.Playing)
                    {
                        System.Threading.Thread.Sleep(20);
                    }
                }
                catch { }
            });
        }
    }
}
