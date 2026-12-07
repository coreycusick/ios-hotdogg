/*
 * FIEMAP producer for SWEET's file-backed HFS+ root.
 * Build for Android arm64; the binary map is embedded verbatim at
 * /chosen/sweet-rootfile-map by tools/mkadt.py. See README.md.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/fiemap.h>
#include <linux/fs.h>
#include <linux/magic.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <unistd.h>

#ifndef EXT4_SUPER_MAGIC
#define EXT4_SUPER_MAGIC 0xef53
#endif
#ifndef FS_ENCRYPT_FL
#define FS_ENCRYPT_FL 0x00000800
#endif

#undef BLOCK_SIZE
#define BLOCK_SIZE 4096ULL
#define MAX_EXTENTS 4096U
#define BATCH_EXTENTS 64U
#define MAP_MAGIC "SWRFEXT1"
#define MAP_VERSION 1U
#define BAD_FIEMAP_FLAGS (FIEMAP_EXTENT_UNKNOWN | FIEMAP_EXTENT_DELALLOC | FIEMAP_EXTENT_ENCODED | \
	FIEMAP_EXTENT_DATA_ENCRYPTED | FIEMAP_EXTENT_NOT_ALIGNED | FIEMAP_EXTENT_DATA_INLINE | \
	FIEMAP_EXTENT_UNWRITTEN | FIEMAP_EXTENT_SHARED)

struct map_header {
	char magic[8];
	uint32_t version;
	uint32_t header_bytes;
	uint32_t total_bytes;
	uint32_t extent_count;
	uint32_t block_size;
	uint32_t reserved;
	uint64_t file_bytes;
	uint64_t partition_first_block; /* ext4 partition-relative physical addresses */
	uint64_t partition_blocks;
	uint64_t checksum;
};

struct map_extent {
	uint64_t logical_block;
	uint64_t physical_block;
	uint64_t block_count;
};

static uint64_t
fnv1a64(const uint8_t *p, size_t n)
{
	uint64_t h = 14695981039346656037ULL;
	for (size_t i = 0; i < n; i++) {
		h ^= p[i];
		h *= 1099511628211ULL;
	}
	return h;
}

static int
fail(const char *what)
{
	fprintf(stderr, "sweetrootmap: %s: %s\n", what, strerror(errno));
	return 1;
}

int
main(int argc, char **argv)
{
	if (argc != 5 || strcmp(argv[1], "map") != 0) {
		fprintf(stderr, "usage: %s map /data/apple/apple.img /dev/block/by-name/userdata output.map\n", argv[0]);
		return 2;
	}
	int fd = open(argv[2], O_RDONLY | O_CLOEXEC);
	if (fd < 0) return fail("open root file");
	struct stat st;
	struct statfs fs;
	if (fstat(fd, &st) || fstatfs(fd, &fs)) return fail("stat root file");
	if (!S_ISREG(st.st_mode) || (uint64_t)st.st_size == 0 || ((uint64_t)st.st_size & (BLOCK_SIZE - 1))) {
		fprintf(stderr, "sweetrootmap: root file must be a nonempty regular file aligned to 4096 bytes\n");
		return 1;
	}
	if ((unsigned long)fs.f_type != EXT4_SUPER_MAGIC) {
		fprintf(stderr, "sweetrootmap: root file filesystem is not ext4 (type=%#lx)\n", (unsigned long)fs.f_type);
		return 1;
	}
	int inode_flags = 0;
	if (ioctl(fd, FS_IOC_GETFLAGS, &inode_flags)) return fail("FS_IOC_GETFLAGS");
	if (inode_flags & FS_ENCRYPT_FL) {
		fprintf(stderr, "sweetrootmap: root file is fscrypt-encrypted; the boot kernel cannot read it\n");
		return 1;
	}
	int pfd = open(argv[3], O_RDONLY | O_CLOEXEC);
	if (pfd < 0) return fail("open userdata block device");
	uint64_t partition_bytes = 0;
	if (ioctl(pfd, BLKGETSIZE64, &partition_bytes)) return fail("BLKGETSIZE64");
	if (!partition_bytes || (partition_bytes & (BLOCK_SIZE - 1))) {
		fprintf(stderr, "sweetrootmap: userdata size is not 4096-byte aligned\n");
		return 1;
	}
	uint64_t file_bytes = (uint64_t)st.st_size;
	struct map_extent *ext = calloc(MAX_EXTENTS, sizeof(*ext));
	if (!ext) return fail("allocate extent list");
	uint32_t count = 0;
	uint64_t cursor = 0;
	bool last = false;
	while (cursor < file_bytes && !last) {
		struct fiemap *fm = calloc(1, sizeof(*fm) + BATCH_EXTENTS * sizeof(struct fiemap_extent));
		if (!fm) return fail("allocate FIEMAP request");
		fm->fm_start = cursor;
		fm->fm_length = file_bytes - cursor;
		fm->fm_flags = FIEMAP_FLAG_SYNC;
		fm->fm_extent_count = BATCH_EXTENTS;
		if (ioctl(fd, FS_IOC_FIEMAP, fm)) return fail("FS_IOC_FIEMAP");
		if (fm->fm_mapped_extents == 0) {
			fprintf(stderr, "sweetrootmap: FIEMAP left a hole at byte %#" PRIx64 "\n", cursor);
			return 1;
		}
		for (uint32_t i = 0; i < fm->fm_mapped_extents; i++) {
			struct fiemap_extent *e = &fm->fm_extents[i];
			if (e->fe_logical != cursor || !e->fe_length || (e->fe_logical & (BLOCK_SIZE - 1)) ||
			    (e->fe_physical & (BLOCK_SIZE - 1)) || (e->fe_length & (BLOCK_SIZE - 1)) ||
			    (e->fe_flags & BAD_FIEMAP_FLAGS)) {
				fprintf(stderr, "sweetrootmap: reject extent logical=%#" PRIx64 " physical=%#" PRIx64
				    " length=%#" PRIx64 " flags=%#x\n", (uint64_t)e->fe_logical, (uint64_t)e->fe_physical,
				    (uint64_t)e->fe_length, e->fe_flags);
				return 1;
			}
			uint64_t physical = e->fe_physical / BLOCK_SIZE;
			uint64_t blocks = e->fe_length / BLOCK_SIZE;
			if (physical >= partition_bytes / BLOCK_SIZE || blocks > partition_bytes / BLOCK_SIZE - physical ||
			    count == MAX_EXTENTS) {
				fprintf(stderr, "sweetrootmap: extent is outside userdata or exceeds the %u-entry limit\n", MAX_EXTENTS);
				return 1;
			}
			ext[count++] = (struct map_extent){ cursor / BLOCK_SIZE, physical, blocks };
			cursor += e->fe_length;
			last = (e->fe_flags & FIEMAP_EXTENT_LAST) != 0;
			if (cursor >= file_bytes) break;
		}
		free(fm);
	}
	close(fd);
	close(pfd);
	if (cursor != file_bytes || count == 0) {
		fprintf(stderr, "sweetrootmap: FIEMAP coverage ends at %#" PRIx64 " of %#" PRIx64 " bytes\n", cursor, file_bytes);
		return 1;
	}
	uint32_t total = (uint32_t)(sizeof(struct map_header) + count * sizeof(struct map_extent));
	uint8_t *blob = calloc(1, total);
	if (!blob) return fail("allocate map blob");
	struct map_header *h = (struct map_header *)blob;
	memcpy(h->magic, MAP_MAGIC, 8);
	h->version = MAP_VERSION;
	h->header_bytes = sizeof(*h);
	h->total_bytes = total;
	h->extent_count = count;
	h->block_size = BLOCK_SIZE;
	h->file_bytes = file_bytes;
	h->partition_first_block = 0;
	h->partition_blocks = partition_bytes / BLOCK_SIZE;
	memcpy(blob + sizeof(*h), ext, count * sizeof(*ext));
	h->checksum = fnv1a64(blob, total);
	int out = open(argv[4], O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (out < 0) return fail("open output map");
	ssize_t written = write(out, blob, total);
	if (written != (ssize_t)total || fsync(out)) return fail("write output map");
	close(out);
	printf("sweetrootmap: %" PRIu64 " MiB; %u extents; %" PRIu64 " userdata blocks; map=%u bytes checksum=%016" PRIx64 "\n",
	    file_bytes >> 20, count, h->partition_blocks, total, h->checksum);
	free(blob);
	free(ext);
	return 0;
}
