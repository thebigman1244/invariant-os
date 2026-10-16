/* SPDX-License-Identifier: MIT
 * Unprivileged Linux x86-64 entry guard. No libc, interpreter or constructors:
 * app-supplied loader environment cannot execute before broker authorization.
 * This helper does not establish a sandbox; the broker must verify it first.
 */
#include <asm/unistd.h>
#include <asm/socket.h>
#include <asm/fcntl.h>

#if !defined(__x86_64__) || defined(__ILP32__)
#error "The launch guard currently supports Linux x86-64 only"
#endif

#define AF_UNIX 1
#define SOCK_SEQPACKET 5
#define MSG_NOSIGNAL 0x4000

struct unix_address { unsigned short family; char path[108]; };
struct peer_credentials { int pid; unsigned int uid; unsigned int gid; };
struct signal_action { unsigned long handler, flags, restorer, mask; };

static long call(long number, long a, long b, long c, long d, long e, long f)
{
    register long r10 __asm__("r10") = d;
    register long r8 __asm__("r8") = e;
    register long r9 __asm__("r9") = f;
    long result;
    __asm__ volatile("syscall" : "=a"(result)
        : "a"(number), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
        : "rcx", "r11", "memory", "cc");
    return result;
}

static unsigned int length(const char *text, unsigned int maximum)
{
    for (unsigned int i = 0; i <= maximum; ++i)
        if (text[i] == '\0') return i;
    return maximum + 1;
}

__attribute__((noreturn))
static void fail(int code)
{
    static const char message[] = "invariant: app launch was not authorized\n";
    call(__NR_write, 2, (long)message, sizeof(message) - 1, 0, 0, 0);
    call(__NR_exit_group, code, 0, 0, 0, 0, 0);
    __builtin_unreachable();
}

__attribute__((noreturn, used, visibility("hidden")))
void guard_main(unsigned long *stack)
{
    unsigned long count = stack[0];
    char **arguments = (char **)(stack + 1);
    if (count < 4 || count > 512 || call(__NR_getuid, 0, 0, 0, 0, 0, 0) == 0
        || call(__NR_geteuid, 0, 0, 0, 0, 0, 0) == 0) fail(125);
    unsigned int path_length = length(arguments[1], 107);
    if (arguments[1][0] != '/' || path_length == 0 || path_length > 107
        || length(arguments[2], 64) != 64 || arguments[3][0] != '/'
        || length(arguments[3], 4095) > 4095) fail(125);
    for (unsigned int i = 0; i < 64; ++i)
        if (!((arguments[2][i] >= '0' && arguments[2][i] <= '9')
            || (arguments[2][i] >= 'a' && arguments[2][i] <= 'f'))) fail(125);

    /* A vanished or unresponsive broker never releases app execution. */
    static const struct signal_action default_action = {0, 0, 0, 0};
    unsigned long no_blocked_signals = 0;
    if (call(__NR_rt_sigaction, 14, (long)&default_action, 0, 8, 0, 0) != 0
        || call(__NR_rt_sigprocmask, 2, (long)&no_blocked_signals, 0, 8, 0, 0) != 0) fail(125);
    call(__NR_alarm, 10, 0, 0, 0, 0, 0);
    long descriptor = call(__NR_socket, AF_UNIX, SOCK_SEQPACKET | O_CLOEXEC, 0, 0, 0, 0);
    if (descriptor < 0) fail(125);
    struct unix_address address;
    address.family = AF_UNIX;
    for (unsigned int i = 0; i <= path_length; ++i) address.path[i] = arguments[1][i];
    if (call(__NR_connect, descriptor, (long)&address, 2 + path_length + 1, 0, 0, 0) != 0) fail(125);
    struct peer_credentials peer;
    unsigned int peer_size = sizeof(peer);
    if (call(__NR_getsockopt, descriptor, SOL_SOCKET, SO_PEERCRED, (long)&peer, (long)&peer_size, 0) != 0
        || peer_size != sizeof(peer) || peer.uid != call(__NR_getuid, 0, 0, 0, 0, 0, 0)) fail(125);

    char request[70];
    request[0] = 'I'; request[1] = 'V'; request[2] = 'G'; request[3] = '1'; request[4] = ' ';
    for (unsigned int i = 0; i < 64; ++i) request[5 + i] = arguments[2][i];
    request[69] = '\n';
    long sent;
    do { sent = call(__NR_sendto, descriptor, (long)request, sizeof(request), MSG_NOSIGNAL, 0, 0); }
    while (sent == -4);  /* EINTR */
    if (sent != sizeof(request)) fail(125);
    char reply[2];
    long received;
    do { received = call(__NR_read, descriptor, (long)reply, sizeof(reply), 0, 0, 0); }
    while (received == -4);
    if (received != 1 || reply[0] != 'G') fail(125);
    call(__NR_close, descriptor, 0, 0, 0, 0, 0);
    call(__NR_alarm, 0, 0, 0, 0, 0, 0);

    /* No shell expansion and no library startup occurs before this exec. */
    char **environment = arguments + count + 1;
    call(__NR_execve, (long)arguments[3], (long)(arguments + 3), (long)environment, 0, 0, 0);
    fail(127);
}

__attribute__((naked, noreturn, visibility("hidden")))
void _start(void)
{
    __asm__ volatile("mov %rsp,%rdi\n"
                     "xor %rbp,%rbp\n"
                     "and $-16,%rsp\n"
                     "call guard_main\n"
                     "ud2\n");
}
