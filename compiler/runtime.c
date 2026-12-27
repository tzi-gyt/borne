/* The few libc services a hosted Borne program needs. KEEP is the durable-memory file, set by the driver. */
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <process.h>
#include <windows.h>
#define BINARY_MODE(fd) _setmode(fd, _O_BINARY)
#define TO_DISK(file) _commit(_fileno(file))
#define REPLACE(from, to) (MoveFileExA(from, to, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) ? 0 : -1)
#else
#include <unistd.h>
#define BINARY_MODE(fd)
#define TO_DISK(file) fsync(fileno(file))
#define REPLACE(from, to) rename(from, to)
#endif
#include <errno.h>
#include <stdio.h>
#include <time.h>

/* `long` is 32 bits on Windows: every size crosses the border as long long. */

unsigned long long host_opaque(unsigned long long x) { return x; }

long long host_clock(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}

void bn_trap(long long line) {
    fprintf(stderr, "false proof, line %lld\n", line);
    _exit(252);
}

long long write_fd(int fd, const void *bytes, long long n) {
    BINARY_MODE(fd);
    return write(fd, bytes, n);
}

long long read_fd(int fd, void *bytes, long long n) {
    BINARY_MODE(fd);
    return read(fd, bytes, n);
}

static int keep_unreadable;

long long keep_read_file(void *bytes, long long n) {
    FILE *f = fopen(KEEP, "rb");
    if (!f) {
        keep_unreadable = errno != ENOENT;
        return 0;
    }
    long long got = fread(bytes, 1, n, f);
    keep_unreadable = ferror(f) != 0;
    fclose(f);
    return got;
}

static int keep_replace(const void *bytes, long long n) {
    FILE *f = fopen(KEEP ".new", "wb");
    if (!f) return -1;
    int bad = fwrite(bytes, 1, n, f) != (size_t)n || fflush(f) || TO_DISK(f);
    return fclose(f) || bad ? -1 : REPLACE(KEEP ".new", KEEP);
}

/* Written aside, forced to the disk, then renamed: a crash leaves the old file or the new one, never half of each.
   A file that exists but could not be read is left alone. */
long long keep_write_file(const void *bytes, long long n) {
    if (!keep_unreadable && keep_replace(bytes, n) == 0) return 0;
    fprintf(stderr, "warning: `keep` variables are not saved: %s\n", KEEP);
    return -1;
}
