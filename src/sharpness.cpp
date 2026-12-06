#include <cstddef>

extern "C" double laplacian_variance(const float* img, int h, int w, double centre_share) {

    int ch = int(h * centre_share / 2);
    int cw = int(w * centre_share / 2);
    int top = h / 2 - ch, bottom = h / 2 + ch;
    int left = w / 2 - cw, right = w / 2 + cw;

    double sum = 0.0, sum_sq = 0.0;
    long n = 0;

    for (int row = top + 1; row < bottom - 1; ++row) {
        for (int col = left + 1; col < right - 1; ++col) {
            const float* p = img + (size_t)row * w + col;
            double lap = 4.0 * p[0] - p[-w] - p[w] - p[-1] - p[1];
            sum += lap;
            sum_sq += lap * lap;
            ++n;
        }
    }
    double mean = sum / n;
    return sum_sq / n - mean * mean; 
    
}