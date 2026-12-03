#ifndef ZR_FILE_H
#define ZR_FILE_H
/* Low-level I/O of the TI runtime library: devices for fopen() file names. */
#include <stdio.h>
/* The TI runtime spells device seek offsets both as fpos_t and as off_t. */
typedef fpos_t off_t;
#define O_RDONLY 0x0000
#define O_WRONLY 0x0001
#define O_RDWR 0x0002
#define O_APPEND 0x0008
#define O_CREAT 0x0200
#define O_TRUNC 0x0400
#define O_BINARY 0x8000
/* Device flags: a single stream or multiple streams may be open at once. */
#define _SSA 0x0000
#define _MSA 0x0008
int add_device(char *name, unsigned flags,
               int (*dopen)(const char *path, unsigned flags, int llv_fd),
               int (*dclose)(int dev_fd),
               int (*dread)(int dev_fd, char *buf, unsigned count),
               int (*dwrite)(int dev_fd, const char *buf, unsigned count),
               off_t (*dlseek)(int dev_fd, off_t offset, int origin),
               int (*dunlink)(const char *path),
               int (*drename)(const char *old_name, const char *new_name));
#endif
