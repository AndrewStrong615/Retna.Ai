// Focus sharpness in C++ (Alejandro): the variance of the Laplacian on the centre of a grey image.
// Same math as sharpness() in rig/capture.py, which uses this when the library is built:
//   python rig/capture.py build-sharpness        (compiles this file into src/ next to it)
// Image: h rows x w columns of float32, row after row. centre_share: the share of each side that is kept
// (0.4 = the middle 40%), where the aerial image of the retina is.

#include <cstddef>

extern "C" double laplacian_variance(const float* img, int h, int w, double centre_share) {

    int ch = int(h * centre_share / 2);
    int cw = int(w * centre_share / 2);
    int top = h / 2 - ch, bottom = h / 2 + ch;
    int left = w / 2 - cw, right = w / 2 + cw;

    double sum = 0.0, sum_sq = 0.0;
    long n = 0;

    // Skip the crop's outer edge: each pixel needs its 4 neighbours inside the crop.
    for (int row = top + 1; row < bottom - 1; ++row) {
        for (int col = left + 1; col < right - 1; ++col) {
            const float* p = img + (size_t)row * w + col;
            double lap = 4.0 * p[0] - p[-w] - p[w] - p[-1] - p[1];
            sum += lap;
            sum_sq += lap * lap;
            ++n;
        }
    }
    if (n == 0) {
        return 0.0;    // image too small for a 3x3 Laplacian in the centre: no detail to measure
    }
    double mean = sum / n;
    return sum_sq / n - mean * mean;
}
