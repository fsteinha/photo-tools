#define _GNU_SOURCE

#include <errno.h>
#include <grp.h>
#include <limits.h>
#include <pwd.h>
#include <shadow.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define MIN_MANAGED_UID 20000
#define MAX_USERNAME_LENGTH 32
#ifndef ACCOUNT_CLI
#define ACCOUNT_CLI "/usr/local/bin/photo-account"
#endif
#define ACCOUNT_ROOT "/var/lib/photo-tools/accounts"
#define HOME_ROOT "/home"
#define COLLECTIONS_ROOT "/var/lib/photo-tools/collections"

static void fail(void) {
    fputs("Account operation rejected.\n", stderr);
    _exit(2);
}

static int valid_username(const char *username) {
    size_t length;

    if (username == NULL) {
        return 0;
    }
    length = strnlen(username, MAX_USERNAME_LENGTH + 1);
    if (length == 0 || length > MAX_USERNAME_LENGTH) {
        return 0;
    }
    for (size_t index = 0; index < length; index++) {
        char character = username[index];
        if (!(
            (character >= 'a' && character <= 'z')
            || character == '_'
            || (index > 0 && character >= '0' && character <= '9')
            || (index > 0 && character == '-')
        )) {
            return 0;
        }
    }
    return 1;
}

static uid_t parse_managed_uid(const char *text) {
    char *end = NULL;
    unsigned long value;

    if (text == NULL || text[0] == '\0') {
        fail();
    }
    for (const char *character = text; *character != '\0'; character++) {
        if (*character < '0' || *character > '9') {
            fail();
        }
    }
    errno = 0;
    value = strtoul(text, &end, 10);
    if (
        errno != 0
        || end == text
        || *end != '\0'
        || value < MIN_MANAGED_UID
        || value > (unsigned long)((uid_t)-1)
    ) {
        fail();
    }
    return (uid_t)value;
}

static unsigned long parse_session_epoch(const char *text) {
    char *end = NULL;
    unsigned long value;

    if (text == NULL || text[0] == '\0') {
        fail();
    }
    for (const char *character = text; *character != '\0'; character++) {
        if (*character < '0' || *character > '9') {
            fail();
        }
    }
    errno = 0;
    value = strtoul(text, &end, 10);
    if (errno != 0 || end == text || *end != '\0' || value == 0) {
        fail();
    }
    return value;
}

static int uid_is_active(uid_t uid) {
    struct passwd *account = getpwuid(uid);
    struct spwd *shadow;
    long today;

    if (account == NULL || account->pw_uid < MIN_MANAGED_UID) {
        return 0;
    }
    shadow = getspnam(account->pw_name);
    if (
        shadow == NULL
        || shadow->sp_pwdp == NULL
        || shadow->sp_pwdp[0] == '\0'
        || shadow->sp_pwdp[0] == '!'
        || shadow->sp_pwdp[0] == '*'
    ) {
        return 0;
    }
    today = (long)(time(NULL) / 86400);
    if (shadow->sp_expire >= 0 && shadow->sp_expire < today) {
        return 0;
    }
    return 1;
}

static void run_account_cli(char **arguments) {
    char *environment[] = {
        "PATH=/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME=/root",
        "PYTHONNOUSERSITE=1",
        NULL,
    };

    if (geteuid() == 0 && getuid() != 0) {
        if (setgroups(0, NULL) != 0 || setgid(0) != 0 || setuid(0) != 0) {
            fputs("Account operation unavailable.\n", stderr);
            _exit(127);
        }
    }
    execve(ACCOUNT_CLI, arguments, environment);
    fputs("Account operation unavailable.\n", stderr);
    _exit(127);
}

int main(int argc, char **argv) {
    char *command[16];
    int count = 0;

    if (argc < 2 || argv[1] == NULL) {
        fail();
    }

    if (strcmp(argv[1], "is-active") == 0) {
        uid_t uid;
        if (argc != 3) {
            fail();
        }
        uid = parse_managed_uid(argv[2]);
        puts(uid_is_active(uid) ? "active" : "inactive");
        return 0;
    }

    if (strcmp(argv[1], "list") == 0) {
        if (argc != 2) {
            fail();
        }
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = "list";
    } else if (strcmp(argv[1], "session-epoch") == 0) {
        if (argc != 3) {
            fail();
        }
        uid_t uid = parse_managed_uid(argv[2]);
        (void)uid;
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = "session-epoch";
        command[count++] = "--uid";
        command[count++] = argv[2];
    } else if (strcmp(argv[1], "session-valid") == 0) {
        if (argc != 4) {
            fail();
        }
        uid_t uid = parse_managed_uid(argv[2]);
        unsigned long epoch = parse_session_epoch(argv[3]);
        (void)uid;
        (void)epoch;
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = "session-valid";
        command[count++] = "--uid";
        command[count++] = argv[2];
        command[count++] = "--epoch";
        command[count++] = argv[3];
    } else if (strcmp(argv[1], "create") == 0) {
        if (argc != 4 || !valid_username(argv[2])) {
            fail();
        }
        if (strcmp(argv[3], "administrator") != 0 && strcmp(argv[3], "regular") != 0) {
            fail();
        }
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = "create";
        command[count++] = "--username";
        command[count++] = argv[2];
        if (strcmp(argv[3], "administrator") == 0) {
            command[count++] = "--administrator";
        }
        command[count++] = "--password-stdin";
    } else if (strcmp(argv[1], "reset-password") == 0) {
        if (argc != 3 || !valid_username(argv[2])) {
            fail();
        }
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = "reset-password";
        command[count++] = "--username";
        command[count++] = argv[2];
        command[count++] = "--password-stdin";
    } else if (strcmp(argv[1], "set-administrator") == 0) {
        if (
            argc != 4
            || !valid_username(argv[2])
            || (strcmp(argv[3], "yes") != 0 && strcmp(argv[3], "no") != 0)
        ) {
            fail();
        }
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = "set-administrator";
        command[count++] = "--username";
        command[count++] = argv[2];
        command[count++] = "--enabled";
        command[count++] = strcmp(argv[3], "yes") == 0 ? "true" : "false";
    } else if (
        strcmp(argv[1], "enable") == 0
        || strcmp(argv[1], "disable") == 0
        || strcmp(argv[1], "remove") == 0
    ) {
        if (argc != 3 || !valid_username(argv[2])) {
            fail();
        }
        command[count++] = ACCOUNT_CLI;
        command[count++] = "--account-root";
        command[count++] = ACCOUNT_ROOT;
        command[count++] = "--home-root";
        command[count++] = HOME_ROOT;
        command[count++] = "--collections-root";
        command[count++] = COLLECTIONS_ROOT;
        command[count++] = argv[1];
        command[count++] = "--username";
        command[count++] = argv[2];
    } else {
        fail();
    }

    command[count] = NULL;
    run_account_cli(command);
    return 127;
}
