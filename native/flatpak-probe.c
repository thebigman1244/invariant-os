/* SPDX-License-Identifier: MIT
 * Disposable VM test payload, never a shipped runtime or launcher.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

static void quoted(const char *value)
{
    putchar('"');
    if (value) for (const unsigned char *p = (const unsigned char *)value; *p; ++p) {
        if (*p == '"' || *p == '\\') printf("\\%c", *p);
        else if (*p < 32) printf("\\u%04x", *p);
        else putchar(*p);
    }
    putchar('"');
}

static void file_value(const char *name)
{
    char data[32769];
    int fd = open(name, O_RDONLY | O_CLOEXEC);
    ssize_t count = fd < 0 ? -1 : read(fd, data, sizeof(data)-1);
    if (fd >= 0) close(fd);
    if (count < 0) count = 0;
    data[count] = 0;
    quoted(data);
}

static int mark(const char *directory, const char *tag, int write_marker, int *created)
{
    char name[4096];
    *created = 0;
    if (!directory || snprintf(name, sizeof(name), "%s/invariant-probe-%s", directory, tag) >= (int)sizeof(name))
        return -1;
    int exists = access(name, F_OK) == 0;
    if (write_marker) {
        int fd = open(name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd >= 0) {
            *created = write(fd, tag, strlen(tag)) == (ssize_t)strlen(tag);
            close(fd);
        }
    }
    return exists;
}

int main(int argc, char **argv)
{
    if (argc != 6) return 2;
    int port = atoi(argv[2]);
    if (port < 1 || port > 65535 || strlen(argv[3]) != 32) return 2;
    for (int i = 0; i < 32; ++i)
        if (!((argv[3][i] >= '0' && argv[3][i] <= '9') || (argv[3][i] >= 'a' && argv[3][i] <= 'f'))) return 2;
    int descriptor = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    struct timeval timeout = {2, 0};
    setsockopt(descriptor, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
    struct sockaddr_in address = {0};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int reachable = descriptor >= 0 && connect(descriptor, (struct sockaddr *)&address, sizeof(address)) == 0;
    if (descriptor >= 0) close(descriptor);
    struct sockaddr_un local = {0};
    local.sun_family = AF_UNIX;
    if (strlen(argv[5]) >= sizeof(local.sun_path)) return 2;
    strcpy(local.sun_path, argv[5]);
    descriptor = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    int host_socket = descriptor >= 0 && connect(descriptor, (struct sockaddr *)&local, sizeof(local)) == 0;
    if (descriptor >= 0) close(descriptor);
    descriptor = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    int broker_socket = descriptor >= 0 && connect(descriptor, (struct sockaddr *)&local, sizeof(local)) == 0;
    if (descriptor >= 0) close(descriptor);
    int inherited_seqpacket_fds = 0;
    for (int fd = 3; fd < 64; ++fd) {
        int type = 0;
        socklen_t size = sizeof(type);
        if (getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size) == 0 && type == SOCK_SEQPACKET)
            inherited_seqpacket_fds++;
    }
    int home_created, tmp_created;
    int home_before = mark(getenv("HOME"), argv[3], strcmp(argv[4], "write") == 0, &home_created);
    int tmp_before = mark("/tmp", argv[3], strcmp(argv[4], "write") == 0, &tmp_created);
    printf("{\"uid\":%u,\"host_file_visible\":%s,\"loopback_reachable\":%s,",
        getuid(), access(argv[1], R_OK) == 0 ? "true" : "false", reachable ? "true" : "false");
    printf("\"host_socket_reachable\":%s,", host_socket ? "true" : "false");
    printf("\"broker_socket_reachable\":%s,\"inherited_seqpacket_fds\":%d,",
        broker_socket ? "true" : "false", inherited_seqpacket_fds);
    printf("\"home_marker_before\":%d,\"tmp_marker_before\":%d,\"home_created\":%d,\"tmp_created\":%d,",
        home_before, tmp_before, home_created, tmp_created);
    printf("\"home\":"); quoted(getenv("HOME"));
    printf(",\"bus\":"); quoted(getenv("DBUS_SESSION_BUS_ADDRESS"));
    printf(",\"display\":"); quoted(getenv("DISPLAY"));
    printf(",\"wayland\":"); quoted(getenv("WAYLAND_DISPLAY"));
    printf(",\"status\":"); file_value("/proc/self/status");
    printf(",\"cgroup\":"); file_value("/proc/self/cgroup");
    printf(",\"flatpak_info\":"); file_value("/.flatpak-info");
    printf(",\"namespaces\":{");
    const char *names[] = {"user", "pid", "mnt", "net", "ipc", "uts"};
    for (unsigned int i = 0; i < sizeof(names)/sizeof(names[0]); ++i) {
        char path[64], target[128];
        snprintf(path, sizeof(path), "/proc/self/ns/%s", names[i]);
        ssize_t length = readlink(path, target, sizeof(target)-1);
        target[length < 0 ? 0 : length] = 0;
        if (i) putchar(',');
        quoted(names[i]); putchar(':'); quoted(target);
    }
    printf("}}\n");
    return 0;
}
