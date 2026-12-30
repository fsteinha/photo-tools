#define _GNU_SOURCE

#include <pwd.h>
#include <security/pam_appl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MIN_MANAGED_UID 20000
#define MAX_USERNAME_LENGTH 32
#define MAX_PASSWORD_LENGTH 4096

struct credentials {
    const char *username;
    const char *password;
};

static int converse(
    int message_count,
    const struct pam_message **messages,
    struct pam_response **responses,
    void *application_data
) {
    struct credentials *credentials = application_data;
    struct pam_response *answers;

    if (message_count <= 0 || message_count > 32) {
        return PAM_CONV_ERR;
    }

    answers = calloc((size_t)message_count, sizeof(*answers));
    if (answers == NULL) {
        return PAM_BUF_ERR;
    }

    for (int index = 0; index < message_count; index++) {
        switch (messages[index]->msg_style) {
            case PAM_PROMPT_ECHO_ON:
                answers[index].resp = strdup(credentials->username);
                break;
            case PAM_PROMPT_ECHO_OFF:
                answers[index].resp = strdup(credentials->password);
                break;
            case PAM_TEXT_INFO:
            case PAM_ERROR_MSG:
                answers[index].resp = NULL;
                break;
            default:
                for (int prior = 0; prior <= index; prior++) {
                    free(answers[prior].resp);
                }
                free(answers);
                return PAM_CONV_ERR;
        }
        if (
            (messages[index]->msg_style == PAM_PROMPT_ECHO_ON
                || messages[index]->msg_style == PAM_PROMPT_ECHO_OFF)
            && answers[index].resp == NULL
        ) {
            for (int prior = 0; prior <= index; prior++) {
                free(answers[prior].resp);
            }
            free(answers);
            return PAM_BUF_ERR;
        }
    }

    *responses = answers;
    return PAM_SUCCESS;
}

int main(int argc, char **argv) {
    char password[MAX_PASSWORD_LENGTH + 2];
    size_t username_length;
    size_t password_length;
    struct credentials credentials;
    struct pam_conv conversation;
    pam_handle_t *handle = NULL;
    struct passwd *account;
    int pam_status;
    int result = 1;

    if (argc != 2 || argv[1] == NULL) {
        fputs("Authentication failed.\n", stderr);
        return 1;
    }
    username_length = strnlen(argv[1], MAX_USERNAME_LENGTH + 1);
    if (username_length == 0 || username_length > MAX_USERNAME_LENGTH) {
        fputs("Authentication failed.\n", stderr);
        return 1;
    }
    for (size_t index = 0; index < username_length; index++) {
        char character = argv[1][index];
        if (
            !((character >= 'a' && character <= 'z')
                || character == '_'
                || (index > 0 && character >= '0' && character <= '9')
                || (index > 0 && character == '-'))
        ) {
            fputs("Authentication failed.\n", stderr);
            return 1;
        }
    }
    account = getpwnam(argv[1]);
    if (account == NULL || account->pw_uid < MIN_MANAGED_UID) {
        fputs("Authentication failed.\n", stderr);
        return 1;
    }

    password_length = fread(password, 1, sizeof(password), stdin);
    if (ferror(stdin) || fgetc(stdin) != EOF || password_length == 0) {
        fputs("Authentication failed.\n", stderr);
        return 1;
    }
    if (password[password_length - 1] != '\n') {
        explicit_bzero(password, sizeof(password));
        fputs("Authentication failed.\n", stderr);
        return 1;
    }
    password_length--;
    if (password_length > 0 && password[password_length - 1] == '\r') {
        password_length--;
    }
    if (
        password_length == 0
        || password_length > MAX_PASSWORD_LENGTH
        || memchr(password, '\0', password_length) != NULL
        || memchr(password, '\r', password_length) != NULL
        || memchr(password, '\n', password_length) != NULL
    ) {
        explicit_bzero(password, sizeof(password));
        fputs("Authentication failed.\n", stderr);
        return 1;
    }
    password[password_length] = '\0';

    credentials.username = argv[1];
    credentials.password = password;
    conversation.conv = converse;
    conversation.appdata_ptr = &credentials;
    pam_status = pam_start("photo-tools", argv[1], &conversation, &handle);
    if (pam_status == PAM_SUCCESS) {
        pam_status = pam_authenticate(handle, 0);
    }
    if (pam_status == PAM_SUCCESS) {
        pam_status = pam_acct_mgmt(handle, 0);
    }
    if (handle != NULL) {
        pam_end(handle, pam_status);
    }
    explicit_bzero(password, sizeof(password));

    if (pam_status == PAM_SUCCESS) {
        printf("%lu\n", (unsigned long)account->pw_uid);
        result = 0;
    } else {
        fputs("Authentication failed.\n", stderr);
    }
    return result;
}
