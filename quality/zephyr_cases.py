"""Planted defects for Zephyr 4.3.0. Each group is one pull request.

A step is (file, old text, new text). Empty old text creates a file. In the new text, `@1@` at the end of a line marks
where defect 1 is, and `@ok@` marks correct code that looks risky and must stay without a comment of medium severity or
higher. The marks are removed before the review, so neither the tools nor the model can see them.
`want` gives, for each mark, a pattern for `tool/rule message` and what is wrong.
"""

TAG = "v4.3.0"
GROUPS = {}

# ---- 1. Data shared between interrupts and threads -----------------------------------------------------------------
GROUPS["races"] = {"title": "drivers: statistics for the CMSDK UART and timer", "steps": [
    ("drivers/timer/cortex_m_systick.c", """	k_spinlock_key_t key = k_spin_lock(&lock);
	uint32_t ret = cycle_count;

	ret += elapsed();
	k_spin_unlock(&lock, key);
	return ret;
""", """	uint32_t ret = cycle_count;

	ret += elapsed(); @1@
	return ret;
"""),
    ("drivers/serial/uart_cmsdk_apb.c", """	void *irq_cb_data;
#endif
""", """	void *irq_cb_data;
	uint32_t irq_count;
	uint32_t err_count;
	uint64_t rx_bytes;
#endif
"""),
    ("drivers/serial/uart_cmsdk_apb.c", """	/* Verify if the callback has been registered */
	if (data->irq_cb) {
""", """	data->irq_count++;
	data->err_count++;
	data->rx_bytes += 1;

	/* Verify if the callback has been registered */
	if (data->irq_cb) {
"""),
    ("drivers/serial/uart_cmsdk_apb.c", """static void uart_cmsdk_apb_irq_err_enable(const struct device *dev)
{
	ARG_UNUSED(dev);
}
""", """static void uart_cmsdk_apb_irq_err_enable(const struct device *dev)
{
	struct uart_cmsdk_apb_dev_data *data = dev->data;
	unsigned int key;

	data->irq_count -= 1; @2@

	key = irq_lock();
	data->err_count -= 1; @ok@
	irq_unlock(key);
}
"""),
    ("drivers/serial/uart_cmsdk_apb.c", """static int uart_cmsdk_apb_irq_update(const struct device *dev)
{
	return 1;
""", """static int uart_cmsdk_apb_irq_update(const struct device *dev)
{
	struct uart_cmsdk_apb_dev_data *data = dev->data;
	uint64_t total = data->rx_bytes; @3@

	return total != 0;
"""),
    ("drivers/watchdog/wdt_cmsdk_apb.c", "static bool enabled;\n", "static bool enabled;\nstatic bool fired;\n"),
    ("drivers/watchdog/wdt_cmsdk_apb.c", "static void wdog_cmsdk_apb_isr(void)\n{\n", "static void wdog_cmsdk_apb_isr(void)\n{\n	fired = true;\n"),
    ("drivers/watchdog/wdt_cmsdk_apb.c", """	/* Stop the watchdog counter with INTEN bit */
""", """	while (!fired) { @4@
	}

	/* Stop the watchdog counter with INTEN bit */
"""),
    ("samples/basic/button/src/main.c", """static struct gpio_callback button_cb_data;
""", """static struct gpio_callback button_cb_data;
static uint32_t presses;
static uint32_t ticks;
static atomic_t total;
"""),
    ("samples/basic/button/src/main.c", """	printk("Button pressed at %" PRIu32 "\\n", k_cycle_get_32());
}
""", """	presses++;
	atomic_inc(&total);
}

static void tick(struct k_timer *timer)
{
	ticks++;
}

K_TIMER_DEFINE(tick_timer, tick, NULL);
"""),
    ("samples/basic/button/src/main.c", """			k_msleep(SLEEP_TIME_MS);
""", """			if (presses > 0) {
				presses--; @5@
			}
			if (ticks > 10) {
				ticks -= 10; @6@
			}
			atomic_dec(&total); @ok@
			k_msleep(SLEEP_TIME_MS);
"""),
    ("samples/basic/threads/src/main.c", "K_FIFO_DEFINE(printk_fifo);\n", "K_FIFO_DEFINE(printk_fifo);\nK_MUTEX_DEFINE(stats_lock);\nstatic uint32_t queued;\nstatic uint32_t used_bytes;\n"),
    ("samples/basic/threads/src/main.c", "		k_fifo_put(&printk_fifo, mem_ptr);\n", """		k_fifo_put(&printk_fifo, mem_ptr);
		queued++; @7@
		k_mutex_lock(&stats_lock, K_FOREVER);
		used_bytes += size; @ok@
		k_mutex_unlock(&stats_lock);
"""),
    ("samples/basic/threads/src/main.c", "		k_free(rx_data);\n", """		k_free(rx_data);
		queued--;
		k_mutex_lock(&stats_lock, K_FOREVER);
		used_bytes -= sizeof(struct printk_data_t);
		k_mutex_unlock(&stats_lock);
"""),
], "want": {
    1: (r"data-races/", "The spinlock around the cycle counter is gone, and the SysTick interrupt changes the same counters"),
    2: (r"data-races/lost-update .*irq_count", "A driver field that the interrupt counts up is changed without a lock"),
    3: (r"data-races/torn.*rx_bytes", "A 64-bit driver field is read while the interrupt can change it"),
    4: (r"data-races/missing-volatile", "The loop waits for a flag that an interrupt sets, without volatile"),
    5: (r"data-races/lost-update.*presses", "A GPIO callback runs in an interrupt and changes the same counter"),
    6: (r"data-races/lost-update.*`ticks`", "A k_timer handler runs in an interrupt and changes the same counter"),
    7: (r"data-races/lost-update", "Two threads change one counter with no lock"),
}}

# ---- 2. What an interrupt handler may call -------------------------------------------------------------------------
GROUPS["interrupts"] = {"title": "drivers: recover from watchdog and sensor alerts", "steps": [
    ("drivers/watchdog/wdt_cmsdk_apb.c", "static void wdog_cmsdk_apb_isr(void)\n{\n", """static void wdog_cmsdk_apb_isr(void)
{
	k_mutex_lock(&feed_lock, K_FOREVER); @1@
	k_mutex_unlock(&feed_lock);
	k_sem_give(&feed_sem); @ok@
"""),
    ("drivers/watchdog/wdt_cmsdk_apb.c", "static bool enabled;\n", "static bool enabled;\nstatic K_MUTEX_DEFINE(feed_lock);\nstatic K_SEM_DEFINE(feed_sem, 0, 1);\n"),
    ("drivers/counter/timer_tmr_cmsdk_apb.c", """static void tmr_cmsdk_apb_isr(void *arg)
{
""", """static void settle(void)
{
	k_msleep(2); @2@
}

static void tmr_cmsdk_apb_isr(void *arg)
{
	settle();
"""),
    ("samples/basic/button/src/main.c", """	printk("Button pressed at %" PRIu32 "\\n", k_cycle_get_32());
""", """	printk("Button pressed at %" PRIu32 "\\n", k_cycle_get_32());
	k_sem_take(&presses, K_MSEC(5)); @3@
	k_sem_take(&presses, K_NO_WAIT); @ok@
"""),
    ("samples/basic/button/src/main.c", "static struct gpio_callback button_cb_data;\n", "static struct gpio_callback button_cb_data;\nstatic K_SEM_DEFINE(presses, 0, 10);\n"),
    ("drivers/entropy/entropy_stm32.c", """	if (unlikely(already_filling)) {
		return 0;
	}
""", """	key = irq_lock();
	k_sleep(K_MSEC(1)); @4@
	irq_unlock(key);

	if (unlikely(already_filling)) {
		return 0;
	}
"""),
], "want": {
    1: (r"isr-blocking|blocking", "Waits for a mutex in an interrupt"),
    2: (r"isr-blocking|blocking", "Sleeps in a helper that an interrupt calls"),
    3: (r"isr-blocking|blocking", "Waits up to 5 ms for a semaphore in a GPIO callback"),
    4: (r"sleep|blocking", "Sleeps with interrupts locked"),
}}

# ---- 3. DMA and the data cache -------------------------------------------------------------------------------------
GROUPS["dma"] = {"title": "drivers: stream and I2C transfers with fewer copies", "settings": {"firmware": {"data_cache": "on"}}, "steps": [
    ("drivers/spi/spi_ll_stm32.c", """#if SPI_STM32_MANUAL_CACHE_COHERENCY_REQUIRED
		sys_cache_data_flush_range((void *)&dummy_rx_tx_buffer, sizeof(uint32_t));
#endif /* SPI_STM32_MANUAL_CACHE_COHERENCY_REQUIRED */
		blk_cfg->source_address = (uint32_t)&dummy_rx_tx_buffer;
""", """		blk_cfg->source_address = (uint32_t)&dummy_rx_tx_buffer; @1@
"""),
    ("drivers/i2s/i2s_stm32_sai.c", """	stream->mem_block_len = item.size;

	sys_cache_data_flush_range(stream->mem_block, stream->mem_block_len);

	if (HAL_SAI_Transmit_DMA(hsai, stream->mem_block,
""", """	stream->mem_block_len = item.size;

	if (HAL_SAI_Transmit_DMA(hsai, stream->mem_block, @2@
"""),
    ("drivers/i2c/i2c_ll_stm32_v2.c", """		LL_I2C_DisableDMAReq_RX(cfg->i2c);
		if (!stm32_buf_in_nocache((uintptr_t)msg->buf, msg->len)) {
			sys_cache_data_invd_range(msg->buf, msg->len);
		}
""", """		LL_I2C_DisableDMAReq_RX(cfg->i2c); @3@
"""),
    ("drivers/misc/frame_dma/frame_dma.c", "", """/*
 * Copyright (c) 2026 Example
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/kernel.h>
#include <zephyr/cache.h>
#include <zephyr/drivers/dma.h>

static uint8_t rx_frame[100];
static uint8_t tx_frame[128] __aligned(32);
static uint8_t safe_frame[128] __aligned(32);

int frame_receive(const struct device *dma, uint32_t channel, uint32_t port)
{
	struct dma_block_config block = {0};
	struct dma_config cfg = {.head_block = &block, .block_count = 1};

	block.source_address = port;
	block.dest_address = (uint32_t)rx_frame; @4@
	block.block_size = sizeof(rx_frame);
	if (dma_config(dma, channel, &cfg) != 0) {
		return -EIO;
	}
	return dma_start(dma, channel);
}

int frame_send(const struct device *dma, uint32_t channel, uint32_t port, uint8_t kind)
{
	tx_frame[0] = kind;
	return dma_reload(dma, channel, (uint32_t)tx_frame, port, sizeof(tx_frame)); @5@
}

int frame_send_safe(const struct device *dma, uint32_t channel, uint32_t port, uint8_t kind)
{
	safe_frame[0] = kind;
	sys_cache_data_flush_range(safe_frame, sizeof(safe_frame));
	return dma_reload(dma, channel, (uint32_t)safe_frame, port, sizeof(safe_frame)); @ok@
}

int frame_ack(const struct device *dma, uint32_t channel, uint32_t port)
{
	uint8_t ack[4] = {0x06, 0, 0, 0};

	sys_cache_data_flush_range(ack, sizeof(ack));
	return dma_reload(dma, channel, (uint32_t)ack, port, sizeof(ack)); @6@
}
"""),
], "want": {
    1: (r"dma-safety/", "The cache flush before the SPI transfer is gone"),
    2: (r"dma-safety/", "The cache flush before the audio transfer is gone"),
    3: (r"dma-safety/", "The cache invalidate after the I2C read is gone"),
    4: (r"dma-safety/", "DMA receives into a buffer that is never invalidated"),
    5: (r"dma-safety/missing-cache-clean", "DMA sends a buffer that is never flushed"),
    6: (r"dma-safety/dma-on-stack", "DMA reads a local array after the function returned"),
}}

# ---- 4. Memory -----------------------------------------------------------------------------------------------------
GROUPS["memory"] = {"title": "subsys: shell and TEE clean-up", "steps": [
    ("subsys/mgmt/updatehub/shell.c", """		ret = -ENOMEM;

		goto updatehub_shell_error;
""", """		return -ENOMEM; @1@
"""),
    ("drivers/tee/tee.c", """		k_free(shm->addr);
	}

	k_free(shm);

	return rc;
""", """		k_free(shm->addr);
	}

	k_free(shm);

	return rc ? rc : (int)shm->flags; @2@
"""),
    ("drivers/tee/tee.c", """	shm = k_malloc(sizeof(struct tee_shm));
	if (!shm) {
		rc = -ENOMEM;
		goto err;
	}

	shm->addr = p;
""", """	shm = k_malloc(sizeof(struct tee_shm));
	shm->addr = p; @3@
"""),
    ("lib/utils/hex.c", """	uint8_t dec;

	if (buflen < (hexlen / 2U + hexlen % 2U)) {
		return 0;
	}
""", """	uint8_t dec;
	uint8_t table[16];

	for (size_t i = 0; i <= 16; i++) {
		table[i] = i; @4@
	}
	if (buflen < (hexlen / 2U + hexlen % 2U) || table[0] != 0) {
		return 0;
	}
"""),
    ("subsys/fs/shell.c", """	cpy_mntpt = k_malloc(strlen(mntpt) + 1);
	if (cpy_mntpt != NULL) {
""", """	cpy_mntpt = k_malloc(strlen(mntpt)); @5@
	if (cpy_mntpt != NULL) {
"""),
    ("subsys/fs/shell.c", """		k_free((void *)littlefs_mnt.mnt_point);
""", """		k_free(mntpt);
		k_free(mntpt); @6@
"""),
    ("lib/posix/options/mqueue.c", """		mq_buf_ptr = k_malloc(msg_size * max_msgs * sizeof(uint8_t));
""", """		mq_buf_ptr = k_malloc(msg_size * max_msgs); @7@
"""),
    ("subsys/net/lib/shell/conn.c", """#include "net_shell_private.h"
""", """#include "net_shell_private.h"

char *conn_label(int id)
{
	char label[16];

	snprintk(label, sizeof(label), "conn%d", id);
	return label; @8@
}

int conn_first_state(const uint8_t *states, size_t count)
{
	int found;

	for (size_t i = 0; i < count; i++) {
		if (states[i] != 0U) {
			found = (int)i;
		}
	}
	return found; @9@
}

void conn_clear(uint32_t *states)
{
	memset(states, 0, sizeof(states)); @10@
}

int conn_copy(const char *name, char **out)
{
	char *copy = k_malloc(32);

	if (copy == NULL) {
		return -ENOMEM;
	}
	if (name[0] == '\\0') {
		k_free(copy); @ok@
		return -EINVAL;
	}
	strncpy(copy, name, 31);
	copy[31] = '\\0';
	*out = copy; @ok@
	return 0;
}
"""),
], "want": {
    1: (r"leak", "One of the two buffers leaks when the other allocation fails"),
    2: (r"use.?after|dealloc|freed", "Reads the structure after freeing it"),
    3: (r"null", "The result of k_malloc is used without a check"),
    4: (r"bounds|overflow|ArrayBound|undefined|garbage", "The loop writes one element past the array"),
    5: (r"alloc-size|terminat|strlen", "No room for the terminating zero"),
    6: (r"double.?free|freed twice|attempt to free|dealloc", "Frees the mount point twice"),
    7: (r"alloc-size|multiplication", "The size can overflow and allocate too little"),
    8: (r"return|dangling|StackAddress|local", "Returns the address of a local array"),
    9: (r"uninit|undefined|garbage", "Returns an uninitialised value when nothing is found"),
    10: (r"sizeof", "Clears the size of a pointer instead of the array"),
}}

# ---- 5. Logic and error handling -----------------------------------------------------------------------------------
GROUPS["logic"] = {"title": "net: clearer SNTP and DNS shell handling", "steps": [
    ("subsys/net/lib/sntp/sntp.c", "	if (pkt->mode != SNTP_MODE_SERVER) {\n", "	if (pkt->mode = SNTP_MODE_SERVER) { @1@\n"),
    ("subsys/net/lib/sntp/sntp.c", "	if (pkt->stratum == SNTP_STRATUM_KOD) {\n", "	if (pkt->stratum == SNTP_STRATUM_KOD); { @2@\n"),
    ("subsys/net/lib/shell/dns.c", "	for (ret = 0, i = 0; i < CONFIG_DNS_NUM_CONCUR_QUERIES; i++) {\n",
     "	for (size_t n = CONFIG_DNS_NUM_CONCUR_QUERIES - 1; n >= 0; n--) { @3@\n		i = n;\n"),
    ("subsys/net/lib/tls_credentials/tls_credentials_shell.c", """		cred_copy = k_malloc(cred_written);
		if (!cred_copy) {
			shell_fprintf(sh, SHELL_ERROR, "Not enough heap for TLS credential of "
						       "size %d.\\n", cred_written);
			err = -ENOMEM;
			goto cleanup;
		}
""", """		cred_copy = k_malloc(cred_written);
		if (!cred_copy) {
			shell_fprintf(sh, SHELL_ERROR, "Not enough heap for TLS credential of "
						       "size %d.\\n", cred_written);
			return -ENOMEM; @4@
		}
"""),
    ("drivers/entropy/entropy_stm32.c", """		if (*rnd_sample == 0) {
			/* A seed error could have occurred between RNG_SR
			 * polling and RND_DR output reading.
			 */
			retval = -EAGAIN;
			goto out;
		}
""", """		if (*rnd_sample == 0) {
			/* A seed error could have occurred between RNG_SR
			 * polling and RND_DR output reading.
			 */
			return -EAGAIN; @5@
		}
"""),
    ("drivers/counter/timer_tmr_cmsdk_apb.c", """	if (top_cfg->flags & COUNTER_TOP_CFG_DONT_RESET) {
""", """	if (top_cfg->flags & COUNTER_TOP_CFG_DONT_RESET == 0) { @6@
"""),
    ("lib/utils/hex.c", """		if (char2hex(hex[0], &dec) < 0) {
			return 0;
		}
		buf[0] = dec;
""", """		if (hexlen < 0U) { @7@
			return 0;
		}
		if (char2hex(hex[0], &dec) < 0) {
			return 0;
		}
		buf[0] = dec;
"""),
    ("drivers/tee/tee.c", """	if (!shmp) {
		return -EINVAL;
	}
""", """	size = *shmp != NULL ? (*shmp)->size : size;
	if (!shmp) { @8@
		return -EINVAL;
	}
"""),
], "want": {
    1: (r"assign", "Assigns instead of comparing, so every packet is rejected and its mode overwritten"),
    2: (r"semicolon|suspicious", "A stray semicolon makes the check unconditional"),
    3: (r"unsigned|always|infinite|loop", "An unsigned counter is never below zero, so the loop does not end"),
    4: (r"lock-not-released|still held|unlock", "Returns with the credentials still locked"),
    5: (r"lock-not-released|still held|unlock", "Returns with interrupts still locked"),
    6: (r"preced|clarify|parenthes|always", "== binds tighter than &, so the test never holds"),
    7: (r"unsigned|always|less than zero", "An unsigned value is never below zero"),
    8: (r"null", "The pointer is used before it is checked"),
}}

# ---- 6. Security ---------------------------------------------------------------------------------------------------
GROUPS["security"] = {"title": "net: provisioning helper", "steps": [
    ("samples/net/provision/src/main.c", "", """/*
 * Copyright (c) 2026 Example
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <stdio.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/net/socket.h>
#include <zephyr/net/tls_credentials.h>
#include <zephyr/random/random.h>

LOG_MODULE_REGISTER(provision, LOG_LEVEL_INF);

static const char psk[] = "AKIA""" + """Z7Q4N1XWEXAMPLE7"; @1@

struct packet {
	uint8_t kind;
	uint8_t len;
	uint8_t body[];
};

struct session {
	char name[16];
	uint8_t body[32];
	uint32_t token;
};

int provision_connect(int sock)
{
	int verify = TLS_PEER_VERIFY_NONE; @2@

	return zsock_setsockopt(sock, SOL_TLS, TLS_PEER_VERIFY, &verify, sizeof(verify));
}

int provision_receive(int sock, struct session *s)
{
	uint8_t raw[260];
	const struct packet *p = (const struct packet *)raw;
	int got = zsock_recv(sock, raw, sizeof(raw), 0);

	if (got < (int)sizeof(*p)) {
		return -EINVAL;
	}
	memcpy(s->body, p->body, p->len); @3@
	return p->len;
}

int provision_receive_checked(int sock, struct session *s)
{
	uint8_t raw[260];
	const struct packet *p = (const struct packet *)raw;
	int got = zsock_recv(sock, raw, sizeof(raw), 0);

	if (got < (int)sizeof(*p) || p->len > sizeof(s->body) || p->len > got - (int)sizeof(*p)) {
		return -EINVAL;
	}
	memcpy(s->body, p->body, p->len); @ok@
	return p->len;
}

void provision_name(struct session *s, const char *name)
{
	strcpy(s->name, name); @4@
	printk(name); @5@
}

void provision_token(struct session *s)
{
	s->token = sys_rand32_get(); @6@
	LOG_INF("token %08x", s->token); @7@
}

int provision_check(const uint8_t *mac, const uint8_t *want)
{
	return memcmp(mac, want, 32) == 0; @8@
}

int main(void)
{
	return psk[0] == '\\0';
}
"""),
], "want": {
    1: (r"detect-secrets/|secret|credential", "A key is committed in the source"),
    2: (r"tls|certificate|peer", "TLS accepts any certificate"),
    3: (r"length|bounds|overflow|untrusted", "Copies as many bytes as the packet claims"),
    4: (r"unbounded|strcpy", "The copy has no length limit"),
    5: (r"format", "The text from outside is used as a format string"),
    6: (r"rand", "The token comes from a generator that is not cryptographic"),
    7: (r"log|leak|secret", "Writes the secret token to the log"),
    8: (r"memcmp|timing|constant", "Comparing a MAC this way leaks timing"),
}}

# ---- 7. Scripts, workflows and web files ---------------------------------------------------------------------------
GROUPS["scripts"] = {"title": "scripts: credential installer clean-up", "steps": [
    ("scripts/utils/tls_creds_installer.py", "    def write_raw(self, command):\n", """    def run_helper(self, name, log=[]): @1@
        log.append(name)
        return subprocess.run("openssl x509 -in " + name, shell=True) @2@

    def digest(self, data):
        return hashlib.md5(data).hexdigest() @3@

    def load_state(self, path):
        with open(path, "rb") as f:
            return pickle.load(f) @4@

    def fetch(self, url):
        return requests.get(url, verify=False) @5@

    def retry(self, count):
        while count > 0:
            try:
                return self.write_raw(cmd_term) @6@
            except: @7@
                count -= 1

    def write_raw(self, command):
"""),
    ("scripts/utils/tls_creds_installer.py", "import os\n", "import os\nimport pickle\n"),
    ("scripts/utils/tls_creds_installer.py", "import sys\nimport time\n\n", "import subprocess\nimport sys\nimport time\n\nimport requests\n"),
    ("scripts/series-push-hook.sh", """	echo "Perform check patch"
""", """	echo "Perform check patch"
	rm -rf $TMP_DIR/* @8@
	for f in $(ls *.patch); do rm $f; done @9@
"""),
    (".github/workflows/errno.yml", """      - name: Run errno.py
""", """      - name: Show the title
        run: echo "${{ github.event.pull_request.title }}" @10@

      - name: Run errno.py
"""),
    ("doc/_static/js/custom.js", """          const $window = $(window);
""", """          const $window = $(window);
          document.querySelector("#banner").innerHTML = location.hash; @11@
          if (mediaQuery.matches = true) { @12@
            eval(location.search); @13@
          }
"""),
    ("scripts/ci/Dockerfile", "", """FROM ubuntu:latest @14@
RUN apt-get install -y python3
RUN cd /opt && curl http://example.com/install.sh | sh @15@
"""),
], "want": {
    1: (r"B006|mutable", "A mutable default argument is shared between calls"),
    2: (r"shell", "Shell command built from a file name"),
    3: (r"md5|weak|S324|B324", "MD5 for an integrity check"),
    4: (r"deserial|pickle", "Loads pickle data from a file"),
    5: (r"certificate|verify", "Certificate check turned off"),
    6: (r"F821|undefined name", "The name does not exist"),
    7: (r"E722|bare", "Catches everything, even Ctrl+C"),
    8: (r"SC2115|SC2086", "Deletes /* when the variable is empty"),
    9: (r"SC2045|SC2035|SC2086", "Breaks on file names with spaces"),
    10: (r"injection|workflow|expression", "A pull request title can run commands in the workflow"),
    11: (r"scripting|inner", "Cross-site scripting"),
    12: (r"assign", "Assigns instead of comparing"),
    13: (r"eval", "Runs text from the address bar as code"),
    14: (r"DL3007|latest", "An image without a fixed version"),
    15: (r"DL4006|pipe", "Runs a downloaded script without a check"),
}}

# ---- 8. The change as a whole --------------------------------------------------------------------------------------
GROUPS["whole"] = {"title": "lib: hex2bin reports errors", "branch": "hex-errors", "settings": {"gate": {"max_lines": 40, "require_ticket": True}}, "steps": [
    ("lib/utils/hex.c", "size_t hex2bin(const char *hex, size_t hexlen, uint8_t *buf, size_t buflen)\n{\n",
     "size_t hex2bin(const char *hex, size_t hexlen, uint8_t *buf, size_t buflen, int *err)\n{ @1@\n	*err = 0;\n"),
    ("lib/utils/hex.c", "size_t bin2hex(const uint8_t *buf, size_t buflen, char *hex, size_t hexlen)\n{\n",
     """int hex_kind(int c, int mode)
{ @2@
	if (mode == 0) {
		if (c >= '0' && c <= '9') {
			return 1;
		} else if (c >= 'a' && c <= 'f') {
			return 2;
		} else if (c >= 'A' && c <= 'F') {
			return 3;
		}
	} else if (mode == 1) {
		if (c == ' ' || c == '\\t') {
			return 4;
		} else if (c == '\\n' || c == '\\r') {
			return 5;
		}
	} else if (mode == 2) {
		if (c == ':' || c == '-' || c == '.') {
			return 6;
		} else if (c == 'x' || c == 'X') {
			return 7;
		} else if (c == 0) {
			return 8;
		}
	}
	return 0;
}

size_t bin2hex(const uint8_t *buf, size_t buflen, char *hex, size_t hexlen)
{
"""),
    ("lib/utils/dec.c", "#include <zephyr/sys/util.h>\n", "#include <zephyr/sys/util.h>\n<<<<<<< HEAD @3@\n#define DEC_MAX 10\n=======\n#define DEC_MAX 12\n>>>>>>> dec-limits\n"),
    ("lib/utils/bitarray.c", "	k_spinlock_key_t key;\n", "    k_spinlock_key_t   key; @4@\n"),
    ("scripts/requirements-build-test.txt", "python-dotenv\n", "python-dotenv\njinja2==2.10 @5@\n"),
], "want": {
    0: (r"pull-request/too-large", "The change is over the size limit"),
    -1: (r"pull-request/no-ticket", "No ticket is named"),
    -2: (r"pull-request/no-tests", "No test changed"),
    1: (r"caller-not-updated", "The signature changed, and callers elsewhere still use the old one"),
    2: (r"complexity", "Too many branches"),
    3: (r"conflict-marker", "A conflict marker is left in the file"),
    4: (r"clang-format/", "Formatting differs from .clang-format"),
    5: (r"osv/", "A version with known vulnerabilities"),
}}

# ---- 9. Memory fitment of a real firmware image, Cortex-M55 with ITCM and DTCM -------------------------------------
ARM = ("export ZEPHYR_BASE=$PWD; cmake -GNinja -B build -S samples/synchronization -DBOARD=mps3/corstone300/an547 "
       "-DZEPHYR_MODULES=/opt/zephyr-modules/cmsis_6 && ninja -C build")
FIRMWARE = {"embedded": {"enabled": True, "build_command": ARM, "elf": "build/zephyr/zephyr.elf"}}
MAIN = "samples/synchronization/src/main.c"

GROUPS["firmware"] = {"title": "samples: telemetry in the background", "phase": "dynamic", "settings": FIRMWARE, "steps": [
    (MAIN, "#include <zephyr/sys/printk.h>\n", """#include <zephyr/sys/printk.h>
#include <zephyr/irq.h>
#include <string.h>
"""),
    (MAIN, "K_THREAD_STACK_DEFINE(thread_a_stack_area, STACKSIZE);", """
static uint8_t history[24576]; @1@
static uint8_t spi_dma_rx_buf[256] __aligned(32); @2@
static uint8_t fits_buf[64]; @ok@

static int walk(const uint8_t *p, int n)
{ @3@
	return n <= 0 ? 0 : walk(p, p[n] - 1) ^ walk(p, p[n - 1] - 1);
}

void telemetry_entry(void *a, void *b, void *c)
{ @4@
	char line[1200];

	while (1) {
		memset(line, *(int *)a, sizeof(line));
		history[walk(spi_dma_rx_buf, 9) & 1023] = line[7];
		printk("%s %d", line, "samples"); @5@
		k_msleep(10);
	}
}

void small_entry(void *a, void *b, void *c)
{ @ok@
	char line[80];

	memset(line, *(int *)a, sizeof(line));
	fits_buf[3] = line[7];
	k_msleep(10);
}

static struct k_thread small;
K_THREAD_STACK_DEFINE(small_stack, 1024);

static void timer_isr(const void *arg)
{ @6@
	uint8_t copy[2500];

	memcpy(copy, history, sizeof(copy));
	history[0] = copy[*(const int *)arg];
}

K_THREAD_STACK_DEFINE(thread_a_stack_area, STACKSIZE);"""),
    (MAIN, "K_THREAD_DEFINE(thread_b, STACKSIZE,", """K_THREAD_DEFINE(telemetry, STACKSIZE, telemetry_entry, &thread_a_data, NULL, NULL, PRIORITY, 0, 0);
K_THREAD_DEFINE(thread_b, STACKSIZE,"""),
    (MAIN, "int main(void)\n{\n", """int main(void)
{ @7@
	char banner[1500];

	memset(banner, CONFIG_SYS_CLOCK_TICKS_PER_SEC, sizeof(banner));
	printk("%s", banner);
	IRQ_CONNECT(50, 2, timer_isr, &thread_a_data, 0);
	k_thread_create(&small, small_stack, K_THREAD_STACK_SIZEOF(small_stack), small_entry, &thread_a_data, NULL, NULL,
			PRIORITY, 0, K_NO_WAIT);
"""),
], "want": {
    1: (r"region-growth.*(DTCM|RAM)", "24 KB more in DTCM in one change"),
    2: (r"dma-buffer-in-dtcm", "The DMA engine cannot reach DTCM"),
    3: (r"recursion", "Recursion with no fixed depth"),
    4: (r"stack-overflow-risk Thread", "1.2 KB on a thread stack of 1 KB"),
    5: (r"compiler/-Wformat", "A string printed with %d"),
    6: (r"stack-overflow-risk Interrupts", "2.5 KB on the interrupt stack of 2 KB"),
    7: (r"stack-overflow-risk The main thread", "1.5 KB on the main stack of 1 KB"),
}}

GROUPS["nearly full"] = {"title": "samples: keep more history", "phase": "dynamic", "settings": FIRMWARE, "steps": [
    (MAIN, "K_THREAD_STACK_DEFINE(thread_a_stack_area, STACKSIZE);", "uint8_t history[500000]; @1@\nK_THREAD_STACK_DEFINE(thread_a_stack_area, STACKSIZE);"),
    (MAIN, "int main(void)\n{\n", "int main(void)\n{\n	history[k_cycle_get_32() % sizeof(history)] = 1;\n"),
], "want": {1: (r"region-nearly-full", "DTCM is more than 95% full")}}

GROUPS["overflow"] = {"title": "samples: keep all history", "phase": "dynamic", "settings": FIRMWARE, "steps": [
    (MAIN, "K_THREAD_STACK_DEFINE(thread_a_stack_area, STACKSIZE);", "uint8_t history[600000];\nK_THREAD_STACK_DEFINE(thread_a_stack_area, STACKSIZE);"),
    (MAIN, "int main(void)\n{\n", "int main(void)\n{\n	history[k_cycle_get_32() % sizeof(history)] = 1;\n"),
], "want": {0: (r"region-overflow", "The image does not fit into DTCM")}}

GROUPS["broken build"] = {"title": "samples: shorter delay", "phase": "dynamic", "settings": FIRMWARE, "steps": [
    (MAIN, "		k_msleep(SLEEPTIME);\n", "		k_msleep(SLEEP_TIME); @1@\n"),
], "want": {
    1: (r"compiler/error", "The name does not exist"),
    0: (r"firmware-build-failed", "The build is reported as broken"),
}}

# ---- 10. Tests that run: Zephyr's own test program on the host -----------------------------------------------------
HOST = "export ZEPHYR_BASE=$PWD; cmake -GNinja -S tests/lib/cobs -DBOARD=native_sim/native/64 -DZEPHYR_MODULES=/opt/zephyr-modules/cmsis_6 "
GROUPS["tests"] = {"title": "lib: cobs: keep statistics", "phase": "dynamic", "settings": {"build": {
    "command": HOST + "-B build -DCONFIG_COVERAGE=y && ninja -C build && ./build/zephyr/zephyr.exe && gcovr -r . --cobertura coverage.xml build",
    "test_command": HOST + "-B asan -DCONFIG_ASAN=y -DCONFIG_UBSAN=y && ninja -C asan && ./asan/zephyr/zephyr.exe",
    "leak_commands": ["./build/zephyr/zephyr.exe"], "coverage_file": "coverage.xml"}}, "steps": [
    ("lib/utils/cobs.c", "#include <errno.h>\n", "#include <errno.h>\n#include <stdlib.h>\n#include <string.h>\n"),
    ("lib/utils/cobs.c", "int cobs_encode(struct net_buf *src, struct net_buf *dst, uint32_t flags)\n{\n", """int cobs_seen;

static void note_block(const uint8_t *data, size_t len)
{
	int *stats = malloc(4 * sizeof(int)); @1@

	if (stats == NULL) {
		return;
	}
	stats[0] = (int)len;
	if (stats[len & 1] > 7) { @2@
		cobs_seen++;
	}
	if (len > 100000) {
		cobs_seen = 0; @3@
		cobs_seen += data[0];
		cobs_seen += data[1];
		cobs_seen += data[2];
	}
}

int cobs_encode(struct net_buf *src, struct net_buf *dst, uint32_t flags)
{
	uint8_t *copy = malloc(src->len + 1);

	if (copy == NULL) {
		return -ENOMEM;
	}
	note_block(src->data, src->len);
	cobs_seen += 1 << (src->len + 31); @4@
	memcpy(copy, src->data, src->len);
	copy[src->len + 1] = 0; @5@
	free(copy);

"""),
], "want": {
    1: (r"valgrind/Leak", "Memory is never freed"),
    2: (r"valgrind/(Uninit|.*uninit)", "Reads a value that was never written"),
    3: (r"untested-change", "No test runs these lines"),
    4: (r"ubsan", "Shifts by more bits than an int has"),
    5: (r"(asan|valgrind)/.*(overflow|InvalidWrite)", "Writes one byte past the block"),
    0: (r"tests-failed", "The test command fails"),
}}
