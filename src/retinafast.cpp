// The slow steps outside the aiming preview in C++ (Alejandro), called from Python by fast_retina.py.
// Same math, in the same order, as the numpy / scikit-learn code they replace; that code stays as the fallback and
// the reference (`python fast_retina.py check` compares the two). Build once per machine:
//
//     python fast_retina.py build
//     = g++ -O3 -ffp-contract=off -shared -fPIC -o src/libretinafast.so src/retinafast.cpp
//
//   cut_disc        crop.crop_circle:     black outside the circle, floor inside, turned 180 degrees
//   mask_rgb        preprocess.enhance:   the photo with everything outside the eye black
//   enhance_finish  preprocess.enhance:   4 * photo - 4 * blurred + 128
//   eight_views     pi_screen:            the 8 turns / flips the model reads, straight into one batch
//   heat_overlay    heat_overlay.overlay: the heat map's colours mixed over the photo
//   blur_rows       rig_sim._blur:        one direction of the Gaussian blur
//   png_rows        fast_retina.save_png: the rows of a PNG file, ready to be packed
//   weighted_auc    analyze.auc:          AUC of one bootstrap round, on scores that are already sorted
//
// Why C++: numpy makes a full-size temporary array for every step; these loops walk the pixels once. scikit-learn sorts
// the same scores again in each of the 2,000 bootstrap rounds; here they are sorted once.
//
// -ffp-contract=off matters on the Pi: without it g++ joins "a * b + c" into one instruction that rounds once instead
// of twice, and the pixels could differ from numpy's by a hair.

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>

// ---------------------------------------------------------------------------------------------------------
// Preparing a photo
// ---------------------------------------------------------------------------------------------------------

// `in`, `out`: side x side RGB pictures. Pixels within side / 2 of the centre are lifted to at least `floor_value`,
// the others become black. rotate180: the last pixel comes first, which is half a turn.
extern "C" void cut_disc(const uint8_t* in, int side, int floor_value, int rotate180, uint8_t* out) {
    const double c = (side - 1) / 2.0;
    const double r2 = (side / 2.0) * (side / 2.0);
    const uint8_t low = (uint8_t)floor_value;
    for (int y = 0; y < side; ++y) {
        const double dy2 = (y - c) * (y - c);
        for (int x = 0; x < side; ++x) {
            const uint8_t* p = in + ((size_t)y * side + x) * 3;
            const size_t to = rotate180 ? (size_t)(side - 1 - y) * side + (side - 1 - x) : (size_t)y * side + x;
            uint8_t* o = out + to * 3;
            const bool inside = dy2 + (x - c) * (x - c) <= r2;
            for (int k = 0; k < 3; ++k) {
                o[k] = !inside ? 0 : (p[k] < low ? low : p[k]);
            }
        }
    }
}

// n pixels; mask: 1 = keep, 0 = black.
extern "C" void mask_rgb(const uint8_t* rgb, const uint8_t* mask, long n, uint8_t* out) {
    for (long i = 0; i < n; ++i) {
        for (int k = 0; k < 3; ++k) {
            out[3 * i + k] = mask[i] ? rgb[3 * i + k] : 0;
        }
    }
}

// The end of preprocess.enhance for n pixels: out = 4 * photo - 4 * average + 128, kept in 0..255, fraction cut off.
// average = blurred / (weight / 255), where `weight` is the blurred eye mask (nullptr: the blurred photo as it is).
// Outside the mask: 128 (grey).
extern "C" void enhance_finish(const uint8_t* rgb, const uint8_t* blurred, const uint8_t* weight, const uint8_t* mask,
                               long n, uint8_t* out) {
    for (long i = 0; i < n; ++i) {
        float w = 1.0f;
        if (weight != nullptr) {
            w = (float)weight[i] / 255.0f;
            if (w < 1e-3f) w = 1e-3f;
        }
        for (int k = 0; k < 3; ++k) {
            const float average = (float)blurred[3 * i + k] / w;
            float v = 4.0f * (float)rgb[3 * i + k] - 4.0f * average + 128.0f;
            if (v < 0.0f) v = 0.0f;
            if (v > 255.0f) v = 255.0f;
            out[3 * i + k] = mask[i] ? (uint8_t)v : 128;
        }
    }
}

// x: one photo (3, s, s). out: (8, 3, s, s) in pi_screen.eight_views' order: as it is, flipped left-right, flipped
// up-down, both; then the same four of the transposed photo (rows and columns swapped).
extern "C" void eight_views(const float* x, int s, float* out) {
    const size_t plane = (size_t)s * s;
    for (int c = 0; c < 3; ++c) {
        const float* in = x + c * plane;
        float* plain = out + c * plane;                 // view 0
        float* turned = out + (4 * 3 + c) * plane;      // view 4
        std::memcpy(plain, in, plane * sizeof(float));
        const int B = 32;                               // in 32 x 32 blocks: a transpose jumps a row per pixel, and
        for (int y0 = 0; y0 < s; y0 += B) {             // whole rows at a time would keep missing the cache
            for (int x0 = 0; x0 < s; x0 += B) {
                for (int y = y0; y < y0 + B && y < s; ++y) {
                    for (int col = x0; col < x0 + B && col < s; ++col) {
                        turned[(size_t)y * s + col] = in[(size_t)col * s + y];
                    }
                }
            }
        }
        for (int base = 0; base < 8; base += 4) {
            const float* from = out + (base * 3 + c) * plane;
            float* lr = out + ((base + 1) * 3 + c) * plane;
            float* ud = out + ((base + 2) * 3 + c) * plane;
            float* both = out + ((base + 3) * 3 + c) * plane;
            for (int y = 0; y < s; ++y) {
                const float* row = from + (size_t)y * s;
                float* mirrored = lr + (size_t)y * s;
                for (int col = 0; col < s; ++col) {
                    mirrored[col] = row[s - 1 - col];
                }
                std::memcpy(ud + (size_t)(s - 1 - y) * s, row, s * sizeof(float));
                std::memcpy(both + (size_t)(s - 1 - y) * s, mirrored, s * sizeof(float));
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------------------
// The heat map over the photo
// ---------------------------------------------------------------------------------------------------------
// heat: n numbers 0..1. ramp: `stops` rows of (position, R, G, B). The colour is read off the ramp between its two
// nearest stops; the more heat, the more of the colour and the less of the photo (heat ^ gamma * max_alpha).

extern "C" void heat_overlay(const uint8_t* rgb, const double* heat, long n, const double* ramp, int stops,
                             double max_alpha, double gamma, uint8_t* out) {
    for (long i = 0; i < n; ++i) {
        const double h = heat[i];
        if (h <= 0.0) {                                  // no heat: the photo, untouched
            for (int k = 0; k < 3; ++k) out[3 * i + k] = rgb[3 * i + k];
            continue;
        }
        int j = 0;
        while (j < stops - 2 && h >= ramp[4 * (j + 1)]) ++j;
        const double* lo = ramp + 4 * j;
        const double* hi = lo + 4;
        const double a = std::pow(h, gamma) * max_alpha;
        for (int k = 0; k < 3; ++k) {
            const double colour = std::nearbyint((hi[k + 1] - lo[k + 1]) / (hi[0] - lo[0]) * (h - lo[0]) + lo[k + 1]);
            double v = (1.0 - a) * (double)rgb[3 * i + k] + a * colour;
            if (v < 0.0) v = 0.0;
            if (v > 255.0) v = 255.0;
            out[3 * i + k] = (uint8_t)std::nearbyint(v);
        }
    }
}

// ---------------------------------------------------------------------------------------------------------
// Gaussian blur, one direction (rig_sim._blur)
// ---------------------------------------------------------------------------------------------------------
// in, out: `count` blocks of n lines, each line `width` floats. Every output line is the sum of its 2 * half + 1
// neighbour lines, each times its weight. Lines past the end are mirrored (the end line itself is not repeated).
//   up-down:    count = 1,      n = height, width = pixels per row * channels
//   left-right: count = height, n = pixels per row, width = channels
// Needs n > half.

extern "C" void blur_rows(const float* in, long count, int n, long width, const float* weights, int half, float* out) {
    const int size = 2 * half + 1;
    std::memset(out, 0, (size_t)count * n * width * sizeof(float));
    for (long b = 0; b < count; ++b) {
        const float* src = in + (size_t)b * n * width;
        float* dst = out + (size_t)b * n * width;
        if (width > 16) {                                // long lines: one output line at a time
            for (int i = 0; i < n; ++i) {
                float* o = dst + (size_t)i * width;
                for (int k = 0; k < size; ++k) {
                    int j = i + k - half;
                    if (j < 0) j = -j;
                    if (j >= n) j = 2 * (n - 1) - j;
                    const float* p = src + (size_t)j * width;
                    const float w = weights[k];
                    for (long x = 0; x < width; ++x) o[x] += w * p[x];
                }
            }
        } else {                                         // short lines: one weight at a time, along the whole block
            for (int k = 0; k < size; ++k) {
                const float w = weights[k];
                const int shift = k - half;
                const int first = shift < 0 ? -shift : 0;            // from here to `last` no mirroring is needed
                const int last = shift > 0 ? n - shift : n;
                for (int i = 0; i < first; ++i) {
                    for (long x = 0; x < width; ++x) dst[i * width + x] += w * src[(-(i + shift)) * width + x];
                }
                const float* p = src + (size_t)(first + shift) * width;
                float* o = dst + (size_t)first * width;
                const long m = (long)(last - first) * width;
                for (long x = 0; x < m; ++x) o[x] += w * p[x];
                for (int i = last; i < n; ++i) {
                    for (long x = 0; x < width; ++x) dst[i * width + x] += w * src[(2 * (n - 1) - i - shift) * width + x];
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------------------
// PNG rows
// ---------------------------------------------------------------------------------------------------------
// A PNG file stores each row as one "filter" byte and then the row. Filter 1 ("Sub") stores each byte minus the same
// colour of the pixel to its left: neighbours are alike, so the numbers become small and pack well. Undone exactly
// by every PNG reader.

extern "C" void png_rows(const uint8_t* rgb, int w, int h, uint8_t* out) {
    const long row_bytes = (long)w * 3;
    for (int y = 0; y < h; ++y) {
        const uint8_t* p = rgb + (size_t)y * row_bytes;
        uint8_t* o = out + (size_t)y * (row_bytes + 1);
        *o++ = 1;
        for (int k = 0; k < 3; ++k) o[k] = p[k];
        for (long x = 3; x < row_bytes; ++x) o[x] = (uint8_t)(p[x] - p[x - 3]);
    }
}

// ---------------------------------------------------------------------------------------------------------
// AUC
// ---------------------------------------------------------------------------------------------------------
// The chance that a random sick eye scores above a random healthy one (ties count half), each eye counted `weight`
// times. order: the eyes from the lowest score to the highest. new_score[i]: 1 where the i-th eye in that order scores
// higher than the one before it, 0 where it ties. Returns -1 when there is no answer (a class is missing, or a weight
// is negative or not a number): Python then asks scikit-learn.

extern "C" double weighted_auc(const uint8_t* sick, const double* weight, const int64_t* order,
                               const uint8_t* new_score, long n) {
    double sick_total = 0.0, healthy_total = 0.0, wins = 0.0;
    double tie_sick = 0.0, tie_healthy = 0.0;            // the eyes that share the current score
    for (long i = 0; i < n; ++i) {
        const int64_t e = order[i];
        const double w = weight[e];
        if (!(w >= 0.0)) return -1.0;
        if (new_score[i]) {
            wins += tie_sick * (healthy_total + 0.5 * tie_healthy);
            healthy_total += tie_healthy;
            sick_total += tie_sick;
            tie_sick = tie_healthy = 0.0;
        }
        if (sick[e]) tie_sick += w; else tie_healthy += w;
    }
    wins += tie_sick * (healthy_total + 0.5 * tie_healthy);
    healthy_total += tie_healthy;
    sick_total += tie_sick;
    if (sick_total <= 0.0 || healthy_total <= 0.0) return -1.0;
    return wins / (sick_total * healthy_total);
}
