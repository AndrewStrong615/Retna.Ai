// The aiming preview's two slow steps in C++ (Alejandro), called from Python by rig/fast_aim.py.
// Same math as the numpy code they replace; the numpy code stays as the fallback and the reference
// (`python rig/fast_aim.py check` compares the two). Build once per machine:
//
//     g++ -O2 -shared -fPIC -o src/libaimfast.so src/aimfast.cpp
//
// 1. yuv420_to_rgb: the camera's small aiming stream (YUV420, 640 x 360) -> RGB      (capture.yuv420_to_rgb)
// 2. ring_stats:    sharpness and glare of the preview square, in one pass           (the end of aim.measure)
//
// Why C++: numpy makes a full-size temporary array for every step (the colour planes, the Laplacian, the
// distances to the centre, the masks), and the Pi 4's memory is slow. These loops walk each pixel once.

#include <cstddef>
#include <cstdint>

// ---------------------------------------------------------------------------------------------------------
// 1. YUV420 -> RGB
// ---------------------------------------------------------------------------------------------------------
// The packed frame (as Picamera2's capture_array("lores") gives it): `h` rows of Y (brightness), each `stride`
// bytes long (stride >= w: rows may be padded; the padding is skipped). Then the U plane and the V plane:
// one value per 2 x 2 block of pixels, (h / 2) rows of (w / 2) values, each row (stride / 2) bytes long.
// U comes first, V right after it.
//
// Full-range BT.601 (as the Pi's still configuration; the same as JPEG), with u = U - 128 and v = V - 128:
//     R = Y + 1.402 v
//     G = Y - 0.344136 u - 0.714136 v
//     B = Y + 1.772 u
// rounded to the nearest whole number and kept within 0..255. `out` is h * w * 3 bytes (R, G, B per pixel,
// row after row) that Python allocates with numpy. w and h must be even (the camera's always are).
// The arithmetic is in float, in the same order as numpy's, so the result equals numpy's (at most 1 off where a
// value sits exactly on a rounding edge).

static inline uint8_t to_byte(float x) {
    x += 0.5f;                       // + 0.5, then cut the fraction = round to nearest (x >= 0 after the clamp)
    if (x < 0.0f) x = 0.0f;
    if (x > 255.0f) x = 255.0f;
    return (uint8_t)x;
}

extern "C" void yuv420_to_rgb(const uint8_t* src, int stride, int w, int h, uint8_t* out) {
    const int half_stride = stride / 2;
    const uint8_t* u_plane = src + (size_t)h * stride;                    // right after the h rows of Y
    const uint8_t* v_plane = u_plane + (size_t)(h / 2) * half_stride;     // right after the U plane

    for (int row = 0; row < h; ++row) {
        const uint8_t* y_row = src + (size_t)row * stride;
        const uint8_t* u_row = u_plane + (size_t)(row / 2) * half_stride;  // two pixel rows share a colour row
        const uint8_t* v_row = v_plane + (size_t)(row / 2) * half_stride;
        uint8_t* o = out + (size_t)row * w * 3;
        for (int col = 0; col < w; ++col) {
            float y = (float)y_row[col];
            float u = (float)u_row[col / 2] - 128.0f;                       // two pixel columns share a colour
            float v = (float)v_row[col / 2] - 128.0f;
            o[0] = to_byte(y + 1.402f * v);
            o[1] = to_byte(y - 0.344136f * u - 0.714136f * v);
            o[2] = to_byte(y + 1.772f * u);
            o += 3;
        }
    }
}

// ---------------------------------------------------------------------------------------------------------
// 2. Sharpness and glare of the preview square
// ---------------------------------------------------------------------------------------------------------
// `grey`: the n x n grey square around the ring (aim.view_square, then grey), one byte per pixel, row after row.
// The ring is centred: centre c = (n - 1) / 2, radius R = n / (2 zoom).
//
//   sharp  variance of the Laplacian (4 * pixel - its four neighbours) over the pixels within 0.6 R of the
//          centre (not on the square's outer edge: each needs its 4 neighbours). Bigger = more fine detail.
//   glare  share of the pixels within R of the centre that are >= glare_level (nearly white): reflections.
//
// One pass does both. The Laplacian of whole-number pixels is a whole number, so its sums are kept exactly in
// 64-bit integers; only the final variance is a double. Either answer is 0 if it has no pixels to count.

extern "C" void ring_stats(const uint8_t* grey, int n, double zoom, int glare_level, double* sharp, double* glare) {
    const double c = (n - 1) / 2.0;
    const double R = n / (2.0 * zoom);
    const double r_sharp2 = (0.6 * R) * (0.6 * R);     // squared distances: no square roots needed
    const double r_ring2 = R * R;

    long long lap_n = 0, lap_sum = 0, lap_sum_sq = 0;
    long long ring_n = 0, white_n = 0;

    for (int row = 0; row < n; ++row) {
        const double dy = row - c;
        const uint8_t* p = grey + (size_t)row * n;
        for (int col = 0; col < n; ++col) {
            const double dx = col - c;
            const double d2 = dx * dx + dy * dy;
            if (d2 > r_ring2) {
                continue;                               // outside the ring: counts for neither
            }
            ++ring_n;
            if (p[col] >= glare_level) {
                ++white_n;
            }
            if (d2 <= r_sharp2 && row > 0 && row < n - 1 && col > 0 && col < n - 1) {
                long long lap = 4LL * p[col] - p[col - n] - p[col + n] - p[col - 1] - p[col + 1];
                lap_sum += lap;
                lap_sum_sq += lap * lap;
                ++lap_n;
            }
        }
    }

    if (lap_n > 0) {
        double mean = (double)lap_sum / lap_n;
        *sharp = (double)lap_sum_sq / lap_n - mean * mean;
    } else {
        *sharp = 0.0;
    }
    *glare = ring_n > 0 ? (double)white_n / ring_n : 0.0;
}
