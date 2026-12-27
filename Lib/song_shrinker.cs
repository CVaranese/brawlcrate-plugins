// Engine of Loaders/Tracklist/shrink_songs.py, compiled by it when first used (Python in BrawlCrate is too slow to
// decode songs). Two ways to make a .brstm smaller:
//
// 1. Loop. A looping file plays intro + loop + loop + ... for ever. If the loop is really the same section k times, or
//    the end of the intro already sounds like the end of the loop, a shorter file plays the same music. For a song
//    that does not loop: if its last part repeats an earlier one up to the end or the fade-out, loop there and drop
//    the rest. Nothing is re-encoded: every block that stays is copied as it is.
// 2. Sample rate. Songs above 32 kHz are converted to 32 kHz, the rate of nearly all Project+ songs, and encoded again
//    with BrawlLib's encoder. Sounds above about 15 kHz are lost.
//
// Loop starts have to lie on a block (0x3800 samples) in a .brstm.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime;
using System.Runtime.InteropServices;
using System.Threading;
using BrawlLib.Internal;
using BrawlLib.Internal.Audio;
using BrawlLib.Internal.IO;
using BrawlLib.Wii.Audio;

namespace SongShrink
{
    // What can be done with one song
    public class SongPlan
    {
        public string Path, Error;           // Error: why the song can't be looked at or was not changed
        public int Rate, Channels;
        public bool Looped;                  // did the song loop before?
        public int OldStart, OldEnd;         // samples
        public bool HasLoop;                 // a shorter loop was found
        public int NewStart, NewEnd;
        public int Repeats = 1;              // how often the section was in the old loop
        public double WorstDb = -200;        // loudest difference between the passes, relative to the music there
        public long OldBytes;
        public long WrittenBytes;            // after shrinking

        public bool HighRate { get { return Error == null && Rate > Shrinker.HighRate; } }

        public long BytesAfter(bool loop, bool rate)
        {
            if (Error != null) return OldBytes;
            bool cut = loop && HasLoop;
            int start = cut ? NewStart : OldStart, end = cut ? NewEnd : OldEnd;
            if (rate && HighRate)
            {
                int newStart, newEnd;
                Shrinker.Convert(Rate, Looped || cut, start, end, out newStart, out newEnd);
                end = newEnd;
            }
            else if (!cut) return OldBytes;
            return Math.Min(OldBytes, Brstm.FileSize(Channels, end));
        }
    }

    // The parts of an ADPCM .brstm
    class Brstm
    {
        public const int BlockSize = 0x2000, BlockSamples = 0x3800;

        public byte[] D;
        public int Adpc, Data, Info, Channels, Rate, LoopStart, Samples, Audio, Blocks, LastTotal;
        public bool Loops;
        public int[] Coefs;                  // offset of each channel's ADPCM info

        public static int I32(byte[] d, int o) { return d[o] << 24 | d[o + 1] << 16 | d[o + 2] << 8 | d[o + 3]; }
        static int U16(byte[] d, int o) { return d[o] << 8 | d[o + 1]; }
        static short S16(byte[] d, int o) { return (short)(d[o] << 8 | d[o + 1]); }
        static void W32(byte[] d, int o, int v)
        {
            d[o] = (byte)(v >> 24); d[o + 1] = (byte)(v >> 16); d[o + 2] = (byte)(v >> 8); d[o + 3] = (byte)v;
        }
        static void W16(byte[] d, int o, int v) { d[o] = (byte)(v >> 8); d[o + 1] = (byte)v; }
        public static int Align(int v, int a) { return (v + a - 1) / a * a; }
        static bool Tag(byte[] d, int o, string t)
        {
            return o >= 0 && o + 4 <= d.Length && d[o] == t[0] && d[o + 1] == t[1] && d[o + 2] == t[2] && d[o + 3] == t[3];
        }

        public static long FileSize(int channels, int samples)
        {
            int blocks = (samples + BlockSamples - 1) / BlockSamples;
            int last = Align((samples - (blocks - 1) * BlockSamples + 13) / 14 * 8, 0x20);
            return 0x40 + Align(0x68 + channels * 0x40, 0x20) + Align(8 + blocks * channels * 4, 0x20) + 0x20
                + ((long)(blocks - 1) * BlockSize + last) * channels;
        }

        public int BlockAt(int block, int channel)
        {
            int size = block == Blocks - 1 ? LastTotal : BlockSize;
            return Audio + block * BlockSize * Channels + channel * size;
        }

        public Brstm(byte[] d)
        {
            D = d;
            const string unknown = "unknown BRSTM layout";
            if (d.Length < 0x100 || !Tag(d, 0, "RSTM") || d[4] != 0xFE || d[5] != 0xFF)
                throw new InvalidDataException("not a BRSTM file");
            int head = I32(d, 0x10);
            Adpc = I32(d, 0x18);
            Data = I32(d, 0x20);
            if (!Tag(d, head, "HEAD") || !Tag(d, Data, "DATA")) throw new InvalidDataException(unknown);
            int b = head + 8;
            Info = b + I32(d, b + 4);
            if (d[Info] != 2) throw new InvalidDataException("not ADPCM");
            Loops = d[Info + 1] != 0;
            Channels = d[Info + 2];
            Rate = U16(d, Info + 4);
            LoopStart = Loops ? I32(d, Info + 8) : 0;
            Samples = I32(d, Info + 12);
            Audio = I32(d, Info + 16);
            Blocks = I32(d, Info + 20);
            LastTotal = I32(d, Info + 40);
            if (!Tag(d, Adpc, "ADPC") || I32(d, Info + 24) != BlockSize || I32(d, Info + 28) != BlockSamples
                || I32(d, Info + 44) != BlockSamples || Channels < 1 || Channels > 8 || Rate == 0 || LoopStart < 0
                || LoopStart % BlockSamples != 0 || LoopStart >= Samples
                || Blocks != (Samples + BlockSamples - 1) / BlockSamples
                || Audio < Data || BlockAt(Blocks - 1, Channels - 1) + LastTotal > d.Length)
                throw new InvalidDataException(unknown);
            int list = b + I32(d, b + 20);   // entry 2: one ADPCM info per channel
            Coefs = new int[Channels];
            for (int c = 0; c < Channels; c++)
                Coefs[c] = b + I32(d, b + I32(d, list + 4 + c * 8 + 4) + 4);
        }

        public short[][] Decode()
        {
            short[][] pcm = new short[Channels][];
            for (int c = 0; c < Channels; c++) pcm[c] = Decode(c);
            return pcm;
        }

        public short[] Decode(int channel)
        {
            byte[] d = D;
            int info = Coefs[channel];
            int[] coef = new int[16];
            for (int i = 0; i < 16; i++) coef[i] = S16(d, info + 2 * i);
            int y1 = S16(d, info + 0x24), y2 = S16(d, info + 0x26);
            short[] pcm = new short[Samples];
            int n = 0;
            for (int block = 0; block < Blocks; block++)
            {
                int p = BlockAt(block, channel);
                int end = Math.Min(Samples, (block + 1) * BlockSamples);
                while (n < end)
                {
                    int ps = d[p], scale = 1 << (ps & 15), set = (ps >> 4 & 7) * 2, c1 = coef[set], c2 = coef[set + 1];
                    for (int i = 0; i < 14 && n < end; i++, n++)
                    {
                        int nib = d[p + 1 + i / 2];
                        nib = (i & 1) == 0 ? nib >> 4 : nib & 15;
                        if (nib > 7) nib -= 16;
                        int v = (nib * scale * 2048 + 1024 + c1 * y1 + c2 * y2) >> 11;
                        if (v > 32767) v = 32767; else if (v < -32768) v = -32768;
                        y2 = y1;
                        y1 = v;
                        pcm[n] = (short)v;
                    }
                    p += 8;
                }
            }
            return pcm;
        }

        // The same file, looping from sample start to sample end and ending there
        public byte[] Cut(short[][] pcm, int start, int end)
        {
            int blocks = (end + BlockSamples - 1) / BlockSamples;
            int lastSamples = end - (blocks - 1) * BlockSamples;
            int lastSize = (lastSamples + 13) / 14 * 8;
            int lastTotal = Align(lastSize, 0x20);
            int ch = Channels;
            int adpcSize = Align(8 + blocks * ch * 4, 0x20);
            int data = Adpc + adpcSize;
            int audio = data + (Audio - Data);
            int size = audio + ((blocks - 1) * BlockSize + lastTotal) * ch;
            byte[] o = new byte[size];

            Array.Copy(D, 0, o, 0, Adpc);                             // header and HEAD
            Array.Copy(D, Adpc, o, Adpc, 8 + blocks * ch * 4);        // one yn1 / yn2 pair per block and channel
            Array.Copy(D, Data, o, data, Audio - Data);
            W32(o, 8, size);
            W32(o, 0x1C, adpcSize);
            W32(o, Adpc + 4, adpcSize);
            W32(o, 0x20, data);
            W32(o, 0x24, size - data);
            W32(o, data + 4, size - data);

            Array.Copy(D, Audio, o, audio, (blocks - 1) * BlockSize * ch);
            for (int c = 0; c < ch; c++)
                Array.Copy(D, BlockAt(blocks - 1, c), o, audio + (blocks - 1) * BlockSize * ch + c * lastTotal, lastSize);

            o[Info + 1] = 1;                                          // loops
            W32(o, Info + 8, start);
            W32(o, Info + 12, end);
            W32(o, Info + 16, audio);
            W32(o, Info + 20, blocks);
            W32(o, Info + 32, lastSize);
            W32(o, Info + 36, lastSamples);
            W32(o, Info + 40, lastTotal);

            // Decoder state at the loop start: that block's first byte and the two samples before it
            for (int c = 0; c < ch; c++)
            {
                W16(o, Coefs[c] + 0x28, D[BlockAt(start / BlockSamples, c)]);
                W16(o, Coefs[c] + 0x2A, start > 0 ? pcm[c][start - 1] : S16(D, Coefs[c] + 0x24));
                W16(o, Coefs[c] + 0x2C, start > 1 ? pcm[c][start - 2] : S16(D, Coefs[c] + 0x26));
            }
            return o;
        }
    }

    static class LoopSearch
    {
        const int Window = 16384;            // samples compared at a time (about half a second)
        const int MaxRepeats = 8;
        const double SilenceRms = 12;        // differences below this (of 32768) don't count: about -69 dB
        const int MinSavedPercent = 3;       // not worth touching a song for less
        const int MinLoopSeconds = 5;
        const int MinMatchSeconds = 8;       // a song that does not loop: this much has to come back
        const int MaxFadeSeconds = 30;

        // Loudest difference allowed between two passes in any half second. The same section twice, measured on P+
        // songs: -28 dB or lower, -9 to -23 after an MP3; different sections: above 0.
        const double MaxDb = -10;
        // Only starting the loop earlier changes the seam of a loop that is fine: for a near-exact match only
        const double MaxDbSeam = -20;

        struct Match
        {
            public double Raw;               // difference between the two places in dB, relative to the music
            public double Shape;             // the same after making them equally loud (for a fade-out)
            public double Gain;              // how loud the later one is, 1 = the same
        }

        static Match Compare(short[][] pcm, int t, int lag, int count)
        {
            double aa = 0, bb = 0, ab = 0;
            for (int c = 0; c < pcm.Length; c++)
            {
                short[] x = pcm[c];
                for (int i = t; i < t + count; i++)
                {
                    double a = x[i], b = x[i + lag];
                    aa += a * a;
                    bb += b * b;
                    ab += a * b;
                }
            }
            double quiet = SilenceRms * SilenceRms * count * pcm.Length;
            double raw = aa + bb - 2 * ab, shape = aa > 0 ? bb - ab * ab / aa : bb;
            Match m;
            m.Gain = aa > quiet ? ab / aa : 1;
            m.Raw = raw <= quiet ? -200 : 10 * Math.Log10(raw / Math.Max(aa, bb));
            m.Shape = shape <= quiet ? -200 : 10 * Math.Log10(shape / bb);
            return m;
        }

        // Goes back from sample "to" for as long as the music at t is the music at t + lag. Returns where that starts.
        static int MatchStart(short[][] pcm, int to, int lag, double maxDb, out double worst)
        {
            worst = -200;
            int t = to;
            while (t >= Window)
            {
                double d = Compare(pcm, t - Window, lag, Window).Raw;
                if (d > maxDb) break;
                if (d > worst) worst = d;
                t -= Window;
            }
            return t;
        }

        static void Take(SongPlan p, int start, int end, int repeats, double worst)
        {
            p.HasLoop = true;
            p.NewStart = start;
            p.NewEnd = end;
            p.Repeats = repeats;
            p.WorstDb = worst;
        }

        public static void Run(SongPlan p, Brstm s, short[][] pcm)
        {
            if (s.Loops) Shorten(p, s, pcm);
            else Find(p, s, pcm);
            if (p.HasLoop && p.OldBytes - p.BytesAfter(true, false) < p.OldBytes * MinSavedPercent / 100) p.HasLoop = false;
        }

        // A song that loops: is the loop the same section several times, or can it start earlier? It has to play the
        // same music for ever, so the new loop length can only be the old one divided by a whole number.
        static void Shorten(SongPlan p, Brstm s, short[][] pcm)
        {
            int length = s.Samples - s.LoopStart;
            for (int k = MaxRepeats; k >= 1; k--)
            {
                if (k > 1 && length / k < MinLoopSeconds * s.Rate) continue;
                int bestStart = int.MaxValue, bestLag = 0;
                double best = 0;
                // One sample either way: a repeat's exact length need not be a whole number of samples
                for (int off = k == 1 ? 0 : -1; off <= (k == 1 ? 0 : 1); off++)
                {
                    int lag = (int)Math.Round((double)length / k) + off;
                    double worst;
                    int start = MatchStart(pcm, k == 1 ? s.LoopStart : s.Samples - lag, lag, k == 1 ? MaxDbSeam : MaxDb,
                        out worst);
                    if (start < bestStart || start == bestStart && worst < best)
                    {
                        bestStart = start;
                        bestLag = lag;
                        best = worst;
                    }
                }
                // The first moments of a repeat may differ: what came before is still ringing
                if (bestStart > s.LoopStart + (k == 1 ? 0 : s.Rate)) continue;
                int from = Brstm.Align(bestStart, Brstm.BlockSamples);
                if (from + bestLag >= s.Samples) continue;
                Take(p, from, from + bestLag, k, best);
                return;
            }
        }

        // A song that does not loop: does its last part repeat an earlier one, up to the end or the fade-out?
        static void Find(SongPlan p, Brstm s, short[][] pcm)
        {
            // A small mono copy (about 1000 Hz) for finding candidates
            int step = Math.Max(1, s.Rate / 1000), n = s.Samples / step, rate = s.Rate / step;
            float[] low = new float[n];
            for (int i = 0; i < n; i++)
            {
                double sum = 0;
                for (int c = 0; c < pcm.Length; c++)
                    for (int j = i * step; j < (i + 1) * step; j++) sum += pcm[c][j];
                low[i] = (float)(sum / step);
            }
            double all = 0;
            for (int i = 0; i < n; i++) all += (double)low[i] * low[i];
            int end = n;                     // without the silence at the end
            while (end > rate)
            {
                double e = 0;
                for (int i = end - rate / 4; i < end; i++) e += (double)low[i] * low[i];
                if (e / (rate / 4) > all / n / 10000) break;
                end -= rate / 4;
            }
            int soundEnd = Math.Min(s.Samples, end * step);

            int size = 5 * rate;
            foreach (int back in new int[] { 1, 8, 16, 30 })
            {
                int at = end - back * rate - size;
                if (at < MinLoopSeconds * rate) continue;
                float[] score = new float[at - MinLoopSeconds * rate + 1];     // by position of the earlier place
                double te = 0;
                for (int i = 0; i < size; i += 2) te += (double)low[at + i] * low[at + i];
                if (te <= 0) continue;
                for (int q = 0; q < score.Length; q++)
                {
                    double ab = 0, aa = 0;
                    for (int i = 0; i < size; i += 2)
                    {
                        double a = low[q + i];
                        ab += a * low[at + i];
                        aa += a * a;
                    }
                    score[q] = aa > 0 ? (float)(ab / Math.Sqrt(aa * te)) : 0;
                }
                for (int tries = 0; tries < 8; tries++)
                {
                    int top = 0;
                    for (int q = 1; q < score.Length; q++) if (score[q] > score[top]) top = q;
                    if (score[top] < 0.8f) break;
                    for (int q = Math.Max(0, top - 50); q < Math.Min(score.Length, top + 50); q++) score[q] = 0;
                    TryLag(p, s, pcm, (at - top) * step, at * step, soundEnd, step);
                }
            }
        }

        static void TryLag(SongPlan p, Brstm s, short[][] pcm, int about, int at, int soundEnd, int step)
        {
            // Exact length, to the sample
            int lag = 0;
            double best = 0;
            for (int l = about - 2 * step; l <= about + 2 * step; l++)
            {
                if (at - l < 0 || at + s.Rate > s.Samples) continue;
                double d = Compare(pcm, at - l, l, s.Rate).Shape;
                if (d < best) { best = d; lag = l; }
            }
            if (lag < MinLoopSeconds * s.Rate) return;

            // Back from the end through the fade-out: the same music, only quieter
            int t = soundEnd - lag, fadeLimit = t - MaxFadeSeconds * s.Rate;
            double gain = 0;
            while (t >= Window)
            {
                Match m = Compare(pcm, t - Window, lag, Window);
                if (m.Raw <= MaxDb) break;
                bool fading = m.Gain < 1.02 && m.Gain > gain * 0.8 - 0.02 && (m.Shape <= MaxDb + 6 || m.Gain < 0.1);
                if (!fading || t < fadeLimit) return;
                gain = Math.Max(gain, m.Gain);
                t -= Window;
            }
            double worst;
            int from = MatchStart(pcm, t, lag, MaxDb, out worst);
            if (t - from < MinMatchSeconds * s.Rate) return;
            from = Brstm.Align(from, Brstm.BlockSamples);
            int end = from + lag;
            if (end > t + lag || end >= s.Samples || p.HasLoop && end >= p.NewEnd) return;
            Take(p, from, end, 1, worst);
        }
    }

    // Samples in memory, for BrawlLib's encoder
    class Pcm : IAudioStream
    {
        readonly short[][] _d;
        readonly int _rate, _start;
        readonly bool _loop;
        int _pos;
        public Pcm(short[][] d, int rate, bool loop, int start) { _d = d; _rate = rate; _loop = loop; _start = start; }
        public WaveFormatTag Format { get { return WaveFormatTag.WAVE_FORMAT_PCM; } }
        public int BitsPerSample { get { return 16; } }
        public int Samples { get { return _d[0].Length; } }
        public int Channels { get { return _d.Length; } }
        public int Frequency { get { return _rate; } }
        public bool IsLooping { get { return _loop; } set { } }
        public int LoopStartSample { get { return _start; } set { } }
        public int LoopEndSample { get { return Samples; } set { } }
        public int SamplePosition { get { return _pos; } set { _pos = value; } }
        public unsafe int ReadSamples(VoidPtr dest, int n)
        {
            short* p = (short*)dest;
            n = Math.Min(n, Samples - _pos);
            for (int i = 0; i < n; i++)
                for (int c = 0; c < _d.Length; c++) *p++ = _d[c][_pos + i];
            _pos += n;
            return n;
        }
        public void Wrap() { _pos = _start; }
        public void Dispose() { }
    }

    public static class Shrinker
    {
        public const int NewRate = 32000, HighRate = 33000;
        const int Crossings = 32, Phases = 4096;       // of the low-pass filter
        const double Cutoff = 0.94;                    // of the highest frequency 32 kHz can hold
        const double MinSnr = 15;                      // dB; below that something went wrong (usual: 27 to 36)

        public static SongPlan Plan(string path)
        {
            SongPlan p = new SongPlan();
            p.Path = path;
            try
            {
                byte[] d = File.ReadAllBytes(path);
                p.OldBytes = d.Length;
                Brstm s = new Brstm(d);
                p.Rate = s.Rate;
                p.Channels = s.Channels;
                p.Looped = s.Loops;
                p.OldStart = s.LoopStart;
                p.OldEnd = s.Samples;
                LoopSearch.Run(p, s, s.Decode());
            }
            catch (OutOfMemoryException) { throw; }
            catch (Exception e) { p.Error = e.Message; }
            return p;
        }

        // Loop points at 32 kHz. The loop keeps its length (to half a sample); its start moves up to the next block
        // and the end moves with it, so the song starts at once and the seam falls on the same music.
        public static void Convert(int rate, bool loops, int start, int end, out int newStart, out int newEnd)
        {
            double r = (double)NewRate / rate;
            if (!loops)
            {
                newStart = 0;
                newEnd = (int)Math.Round(end * r);
                return;
            }
            int length = (int)Math.Round((end - start) * r);
            newStart = Brstm.Align((int)Math.Ceiling(start * (double)length / (end - start)), Brstm.BlockSamples);
            newEnd = newStart + length;
        }

        public static byte[] Shrink(SongPlan p, bool loop, bool rate)
        {
            Brstm s = new Brstm(File.ReadAllBytes(p.Path));
            bool cut = loop && p.HasLoop;
            short[][] pcm = s.Decode();
            if (rate && p.HighRate) s.D = null;            // not needed any more, and memory is short
            int start = cut ? p.NewStart : p.OldStart, end = cut ? p.NewEnd : p.OldEnd;
            if (!(rate && p.HighRate)) return cut ? s.Cut(pcm, start, end) : null;

            bool loops = s.Loops || cut;
            int newStart, newEnd;
            Convert(s.Rate, loops, start, end, out newStart, out newEnd);
            double step = loops ? (double)(end - start) / (newEnd - newStart) : (double)s.Rate / NewRate;
            for (int c = 0; c < pcm.Length; c++) pcm[c] = Resample(pcm[c], loops, start, end, step, newEnd);

            byte[] o;
            using (FileMap m = RSTMConverter.Encode(new Pcm(pcm, NewRate, loops, newStart), null))
            {
                o = new byte[m.Length];
                Marshal.Copy((IntPtr)m.Address, o, 0, o.Length);
            }
            Check(o, pcm, loops, newStart);
            return o;
        }

        static void Check(byte[] o, short[][] pcm, bool loops, int start)
        {
            Brstm s = new Brstm(o);
            if (s.Loops != loops || s.LoopStart != start || s.Samples != pcm[0].Length || s.Channels != pcm.Length)
                throw new InvalidDataException("encoding failed: wrong length or loop");
            double sum = 0, err = 0;
            for (int c = 0; c < pcm.Length; c++)
            {
                short[] x = pcm[c], y = s.Decode(c);
                for (int i = 0; i < x.Length; i++)
                {
                    double e = x[i] - y[i];
                    err += e * e;
                    sum += (double)x[i] * x[i];
                }
            }
            if (err > 100.0 * s.Samples * s.Channels && 10 * Math.Log10(sum / err) < MinSnr)
                throw new InvalidDataException("encoding failed: too noisy");
        }

        static float[] _kernel;
        static double _kernelStep;
        static readonly object _lock = new object();

        // Windowed sinc: [phase * taps + tap]
        static float[] Kernel(double step, int half)
        {
            lock (_lock)
            {
                int taps = 2 * half;
                if (_kernel != null && _kernel.Length == (Phases + 1) * taps && Math.Abs(_kernelStep - step) < 1e-4)
                    return _kernel;
                float[] k = new float[(Phases + 1) * taps];
                double fc = Cutoff / step, i0 = Bessel(7);
                for (int f = 0; f <= Phases; f++)
                {
                    double sum = 0;
                    for (int i = 0; i < taps; i++)
                    {
                        double x = i - half + 1 - (double)f / Phases, w = x / half;
                        double v = x == 0 ? fc : Math.Sin(Math.PI * fc * x) / (Math.PI * x);
                        v *= Math.Abs(w) >= 1 ? 0 : Bessel(7 * Math.Sqrt(1 - w * w)) / i0;
                        k[f * taps + i] = (float)v;
                        sum += v;
                    }
                    for (int i = 0; i < taps; i++) k[f * taps + i] = (float)(k[f * taps + i] / sum);
                }
                _kernelStep = step;
                return _kernel = k;
            }
        }

        static double Bessel(double x)
        {
            double sum = 1, t = 1;
            for (int i = 1; i < 40; i++) { t *= x / 2 / i; sum += t * t; }
            return sum;
        }

        static unsafe short[] Resample(short[] x, bool loops, int start, int end, double step, int count)
        {
            int half = (int)Math.Ceiling(Crossings * step), taps = 2 * half;
            float[] kernel = Kernel(step, half);
            // The song as it is played, with room for the filter: silence, up to the end, then on from the loop start
            short[] z = new short[(int)(count * step) + 2 * half + 4];
            int length = end - start;
            for (int i = 0; i < z.Length - half; i++)
                z[i + half] = i < end ? x[i] : loops ? x[start + (i - start) % length] : (short)0;
            short[] o = new short[count];
            fixed (short* pz = z)
            fixed (float* pk = kernel)
            {
                for (int n = 0; n < count; n++)
                {
                    double pos = n * step;
                    int i0 = (int)pos, f = (int)((pos - i0) * Phases + 0.5);
                    short* a = pz + i0 + 1;                          // first tap: half - 1 samples before pos
                    float* k = pk + f * taps;
                    double v = 0;
                    for (int i = 0; i < taps; i++) v += a[i] * k[i];
                    v = Math.Round(v);
                    o[n] = (short)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
                }
            }
            return o;
        }
    }

    // Works through a list of songs in the background; the window keeps polling Done / Finished
    public class Batch
    {
        public volatile int Done;
        public volatile bool Finished, Cancel;
        public string Crash;
        public readonly SongPlan[] Songs;            // null: not looked at (cancelled)
        readonly Action<int> _work;
        readonly List<int> _again = new List<int>();
        int _next = -1;

        // BrawlCrate is a 32-bit program with 2 GB for everything, and a song needs about 15 times its size while it
        // is worked on: songs only run side by side while their files add up to less than this
        const long Budget = 24 << 20;
        readonly long[] _sizes;
        readonly object _gate = new object();
        long _inUse;

        Batch(SongPlan[] songs, long[] sizes, Action<int> work) { Songs = songs; _sizes = sizes; _work = work; }

        static long SizeOf(string path)
        {
            FileInfo f = new FileInfo(path);
            return f.Exists ? f.Length : 0;
        }

        public static Batch Scan(string[] paths)
        {
            SongPlan[] r = new SongPlan[paths.Length];
            return new Batch(r, Array.ConvertAll(paths, SizeOf), i => r[i] = Shrinker.Plan(paths[i])).Start();
        }

        // Replaces the songs. originals: folder the old files are moved to, or null to delete them.
        public static Batch Shrink(SongPlan[] songs, bool loop, bool rate, string strm, string originals)
        {
            return new Batch(songs, Array.ConvertAll(songs, p => p.OldBytes), i =>
            {
                SongPlan p = songs[i];
                try
                {
                    byte[] d = Shrinker.Shrink(p, loop, rate);
                    if (d == null || d.Length >= p.OldBytes) return;
                    Replace(p.Path, d, originals == null ? null : originals + p.Path.Substring(strm.Length));
                    p.WrittenBytes = d.Length;
                }
                catch (OutOfMemoryException) { throw; }
                catch (Exception e) { p.Error = e.Message; }
            }).Start();
        }

        // The song's own file is only touched once the new one is completely written
        static void Replace(string path, byte[] d, string keepAs)
        {
            string tmp = path + ".new", old = path + ".old";
            try
            {
                File.WriteAllBytes(tmp, d);
                // Shrunk before: the first original is the one to keep
                bool keep = keepAs != null && !File.Exists(keepAs);
                if (keep) Directory.CreateDirectory(Path.GetDirectoryName(keepAs));
                string to = keep ? keepAs : old;
                File.Move(path, to);
                try { File.Move(tmp, path); }
                catch { File.Move(to, path); throw; }
                if (!keep) File.Delete(old);
            }
            catch
            {
                if (File.Exists(tmp)) File.Delete(tmp);
                throw;
            }
        }

        Batch Start()
        {
            Thread main = new Thread(Run);
            main.IsBackground = true;
            main.Start();
            return this;
        }

        void Run()
        {
            try
            {
                Thread[] t = new Thread[Math.Max(1, Math.Min(3, Environment.ProcessorCount / 2))];
                for (int i = 0; i < t.Length; i++)
                {
                    t[i] = new Thread(Worker);
                    t[i].IsBackground = true;
                    t[i].Priority = ThreadPriority.BelowNormal;
                    t[i].Start();
                }
                foreach (Thread x in t) x.Join();
                foreach (int i in _again)            // did not fit into memory: once more, one at a time
                {
                    if (Cancel) break;
                    Clean();
                    try { _work(i); }
                    catch (OutOfMemoryException)
                    {
                        if (Songs[i] == null) Songs[i] = new SongPlan();
                        Songs[i].Error = "not enough memory";
                    }
                    Done++;
                }
            }
            catch (Exception e) { Crash = e.ToString(); }
            Finished = true;
        }

        static void Clean()
        {
            GCSettings.LargeObjectHeapCompactionMode = GCLargeObjectHeapCompactionMode.CompactOnce;
            GC.Collect();
        }

        void Worker()
        {
            while (!Cancel)
            {
                int i = Interlocked.Increment(ref _next);
                if (i >= Songs.Length) return;
                lock (_gate)
                {
                    while (_inUse > 0 && _inUse + _sizes[i] > Budget) Monitor.Wait(_gate);
                    if (Cancel) return;
                    _inUse += _sizes[i];
                }
                try
                {
                    _work(i);
                    lock (_again) Done++;
                }
                catch (OutOfMemoryException) { lock (_again) _again.Add(i); }
                catch (Exception e) { Crash = e.ToString(); lock (_again) Done++; }
                if (i % 2 == 1) Clean();
                lock (_gate)
                {
                    _inUse -= _sizes[i];
                    Monitor.PulseAll(_gate);
                }
            }
        }
    }
}
