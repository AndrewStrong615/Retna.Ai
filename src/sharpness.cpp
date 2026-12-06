
#include <cstddef>

extern "C" double sharpness(const float* img, int w, double centre_share)
{
   
    int ch = int (h * centre_share / 2);
    int cw = int (w * centre_share / 2);
    int top = h / 2 -ch, bottom = h / 2 + ch;
    int left = w / 2 - cw, right = w / 2 + cw;

    double sum = 0.0;
    double sum_sq = 0.0;
    long n = 0;
    int count = 0;

    for (int spot = top + 1; spot < bottom - 1; ++spot)
    {
        for (int s = left + 1; s < right - 1; ++s)
        {
            double lap = img[spot * w + s];
            sum += lap;
            sum_sq += lap * lap;
            n++;
        }
    }


}