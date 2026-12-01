// Small TCP connect probe: netpulse-probe HOST PORT [COUNT] [TIMEOUT_MS]
// Prints one JSON object: sent, ok, loss_pct, min_ms, avg_ms, max_ms.
#include <arpa/inet.h>
#include <fcntl.h>
#include <netdb.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cerrno>
#include <cstring>
#include <vector>

static double connect_once(const char *host, const char *port, int timeout_ms) {
    addrinfo hints{}, *res = nullptr;
    hints.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(host, port, &hints, &res) != 0 || !res) return -1.0;
    int fd = socket(res->ai_family, res->ai_socktype, res->ai_protocol);
    if (fd < 0) { freeaddrinfo(res); return -1.0; }
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK);
    auto start = std::chrono::steady_clock::now();
    int rc = connect(fd, res->ai_addr, res->ai_addrlen);
    double elapsed = -1.0;
    if (rc == 0) {
        elapsed = 0.0;
    } else if (errno == EINPROGRESS) {
        pollfd p{fd, POLLOUT, 0};
        if (poll(&p, 1, timeout_ms) == 1) {
            int err = 0;
            socklen_t len = sizeof(err);
            getsockopt(fd, SOL_SOCKET, SO_ERROR, &err, &len);
            if (err == 0) elapsed = 0.0;
        }
    }
    if (elapsed == 0.0) {
        elapsed = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
    }
    close(fd);
    freeaddrinfo(res);
    return elapsed;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        std::fprintf(stderr, "usage: %s HOST PORT [COUNT] [TIMEOUT_MS]\n", argv[0]);
        return 2;
    }
    int count = argc > 3 ? std::atoi(argv[3]) : 5;
    int timeout_ms = argc > 4 ? std::atoi(argv[4]) : 1000;
    if (count < 1) count = 1;
    std::vector<double> times;
    for (int i = 0; i < count; ++i) {
        double t = connect_once(argv[1], argv[2], timeout_ms);
        if (t >= 0) times.push_back(t);
    }
    double loss = 100.0 * (count - (int)times.size()) / count;
    if (times.empty()) {
        std::printf("{\"sent\": %d, \"ok\": 0, \"loss_pct\": %.1f, \"min_ms\": null, \"avg_ms\": null, \"max_ms\": null}\n", count, loss);
        return 1;
    }
    double sum = 0;
    for (double t : times) sum += t;
    std::printf("{\"sent\": %d, \"ok\": %d, \"loss_pct\": %.1f, \"min_ms\": %.3f, \"avg_ms\": %.3f, \"max_ms\": %.3f}\n",
                count, (int)times.size(), loss, *std::min_element(times.begin(), times.end()),
                sum / times.size(), *std::max_element(times.begin(), times.end()));
    return 0;
}
