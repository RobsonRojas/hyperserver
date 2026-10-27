/* Brotli compressor for generated site variants (openspec: productionize-runtime-p1, 2.1).
 * Usage: brotli_compress <input> <output>   (quality 11, window 22)
 * Exit 0 on success. Used by ai-landing-engine/compression.py. */
#include <brotli/encode.h>
#include <stdio.h>
#include <stdlib.h>

static int read_all(const char *path, unsigned char **buf, size_t *len) {
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (size < 0) { fclose(f); return -1; }
    *buf = malloc((size_t)size ? (size_t)size : 1);
    if (!*buf) { fclose(f); return -1; }
    *len = fread(*buf, 1, (size_t)size, f);
    fclose(f);
    return *len == (size_t)size ? 0 : -1;
}

int main(int argc, char **argv) {
    if (argc != 3) { fprintf(stderr, "usage: %s <input> <output>\n", argv[0]); return 64; }
    unsigned char *in = NULL;
    size_t in_len = 0;
    if (read_all(argv[1], &in, &in_len) != 0) { fprintf(stderr, "read failed\n"); return 1; }
    size_t out_cap = BrotliEncoderMaxCompressedSize(in_len);
    unsigned char *out = malloc(out_cap ? out_cap : 1);
    size_t out_len = out_cap;
    int ok = out && BrotliEncoderCompress(11, 22, BROTLI_MODE_TEXT, in_len, in, &out_len, out);
    FILE *f = ok ? fopen(argv[2], "wb") : NULL;
    int written = f && fwrite(out, 1, out_len, f) == out_len;
    if (f) fclose(f);
    free(in);
    free(out);
    if (!ok || !written) { fprintf(stderr, "compress failed\n"); return 1; }
    return 0;
}
