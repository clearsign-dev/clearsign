/*
 * Copyright 2023, UNSW
 *
 * SPDX-License-Identifier: BSD-2-Clause
 */
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include <microkit.h>
#include <libvmm/libvmm.h>

/* ClearSign has hardened and tested only the QEMU AArch64 integration. The
 * upstream example also contains x86 and physical-board paths; some of those
 * pass a serial device directly to the untrusted guest, which violates the
 * trusted-display boundary. Refuse to compile those latent configurations. */
#if !defined(BOARD_qemu_virt_aarch64) || !defined(CONFIG_ARCH_ARM) || defined(CONFIG_ARCH_X86_64)
#error "ClearSign Linux signer supports only BOARD_qemu_virt_aarch64"
#endif

/*
 * As this is just an example, for simplicity we just make the size of the
 * guest's "RAM" the same for all platforms. For just booting Linux with a
 * simple user-space, 0x10000000 bytes (256MB) is plenty.
 */
#define GUEST_RAM_SIZE 0x10000000

/* These constants depend on the QEMU AArch64 device tree. */
#define GUEST_RAM_START_GPA 0x40000000
#define GUEST_DTB_GPA 0x4f000000
#define GUEST_INIT_RAM_DISK_GPA 0x4d000000

/* For simplicity we just enforce the serial IRQ channel number to be the same
 * across platforms. */
#define SERIAL_IRQ_CH 1

#define SERIAL_IRQ 33

/* Data for the guest's kernel image. */
extern char _guest_kernel_image[];
extern char _guest_kernel_image_end[];
/* Data for the initial RAM disk to be passed to the kernel. */
extern char _guest_initrd_image[];
extern char _guest_initrd_image_end[];

/* Data for the device tree to be passed to the kernel. */
extern char _guest_dtb_image[];
extern char _guest_dtb_image_end[];

/* Microkit will set this variable to the start of the guest RAM memory region. */
uintptr_t guest_ram_vaddr;

/* ---- Signer compartment integration ------------------------------------------
 * The guest (Linux, untrusted) writes a request into a shared region, then writes
 * to an unmapped "doorbell" address. That write traps into this VMM, which
 * notifies the signer protection domain. The VMM never reads or edits the request
 * or the review: it only forwards the signal. */
#define SIGNER_CH 2
#define CHECK_SEND_CH 3
#define CHECK_RECEIVE_CH 4
#define SIGNER_DOORBELL_GPA 0x60200000
#define SIGNER_DOORBELL_SIZE 0x1000
#define SIGNER_REVIEW_GPA 0x60100000
#define SIGNER_REVIEW_SIZE 0x10000

/* ---- The guest's console --------------------------------------------------
 * The guest used to have the serial device mapped into it, which meant the
 * untrusted side could write anything to the same screen the signer reports on,
 * including lines that look exactly like the signer's. A review a person reads
 * from a channel the attacker can write is not a review.
 *
 * The device now belongs to this VMM. The guest's view of it is unmapped, so
 * its writes trap here and are relayed one line at a time behind a prefix it
 * cannot produce. What the signer prints, only the signer can print. */
#define GUEST_UART_GPA 0x9000000
#define GUEST_UART_SIZE 0x1000
#define UART_DR 0x00   /* data register: writes are characters */
#define UART_FR 0x18   /* flag register: reads tell the driver it may send */
#define UART_FR_RXFE (1 << 4) /* receive FIFO empty: always, the guest has no input here */
#define UART_FR_TXFE (1 << 7) /* transmit FIFO empty: always, since we never queue */
/* The AMBA bus identifies a device by eight ID registers at the end of its page.
 * Without them the PL011 driver does not recognise what it is talking to, gives
 * up, and Linux falls back to a console that goes nowhere — which is how this
 * change first showed up: the guest booted in silence. These are the values
 * QEMU's own PL011 reports. */
#define UART_ID_FIRST 0xfe0
static const uint8_t uart_id[8] = { 0x11, 0x10, 0x14, 0x00, 0x0d, 0xf0, 0x05, 0xb1 };
#define GUEST_LINE_MAX 240

static char guest_line[GUEST_LINE_MAX];
static size_t guest_line_len;

static void guest_console_flush(void)
{
    if (guest_line_len == 0) {
        return;
    }
    guest_line[guest_line_len] = 0;
    microkit_dbg_puts("GUEST|");
    microkit_dbg_puts(guest_line);
    microkit_dbg_puts("\n");
    guest_line_len = 0;
}

static void guest_console_putchar(char c)
{
    if (c == '\n' || c == '\r') {
        guest_console_flush();
        return;
    }
    /* Anything that is not plainly printable is shown as a dot rather than sent
     * to the terminal: the guest must not be able to move the cursor, clear the
     * screen, or start a colour sequence on a display the signer shares. */
    char safe = (c >= 0x20 && c < 0x7f) ? c : '.';
    if (guest_line_len + 1 >= GUEST_LINE_MAX) {
        guest_console_flush();
    }
    guest_line[guest_line_len++] = safe;
}

static bool guest_uart(size_t vcpu_id, size_t offset, size_t fsr, seL4_UserContext *regs, void *data)
{
    if (fault_is_write(fsr)) {
        if (offset == UART_DR) {
            guest_console_putchar((char)(fault_get_data(regs, fsr) & 0xff));
        }
        /* Every other register write is accepted and dropped: the guest may
         * configure a UART it does not have. */
        return true;
    }
    /* Reads: a transmitter that is always ready, nothing to receive, and the
     * identification the driver needs to bind at all. Zero elsewhere, so it
     * never waits for a device that is not there. */
    uint64_t value = 0;
    if (offset == UART_FR) {
        value = UART_FR_TXFE | UART_FR_RXFE;
    } else if (offset >= UART_ID_FIRST) {
        /* One register every four bytes, eight of them, ending the page. */
        size_t index = (offset - UART_ID_FIRST) / 4;
        if (index < sizeof(uart_id)) {
            value = uart_id[index];
        }
    }
    return fault_advance(vcpu_id, regs, GUEST_UART_GPA + offset, fsr, value);
}

static bool signer_doorbell(size_t vcpu_id, size_t offset, size_t fsr, seL4_UserContext *regs, void *data)
{
    if (fault_is_write(fsr)) {
        LOG_VMM("guest rang the signer doorbell; notifying signer compartment\n");
        microkit_notify(SIGNER_CH);
    }
    return true; /* ignore reads; always resume the guest past the faulting instruction */
}

static bool signer_review_fault(size_t vcpu_id, size_t offset, size_t fsr, seL4_UserContext *regs, void *data)
{
    if (fault_is_write(fsr)) {
        microkit_dbg_puts("VMM|blocked guest write to signer review region\n");
        /* This is a terminal violation. Cancel the fault IPC before the
         * next receive instead of leaving a live reply on the VMM. */
        microkit_vcpu_stop(vcpu_id);
        microkit_dbg_puts("VMM|guest vCPU suspended after review write\n");
        microkit_notify(CHECK_SEND_CH);
    }
    /* The review mapping is read-only. Never emulate or advance a faulting
     * write: returning false leaves the violating guest stopped. */
    return false;
}

void init(void)
{
    /* Initialise the VMM, the VCPU(s), and start the guest */
    LOG_VMM("starting \"%s\"\n", microkit_name);

    arch_guest_init_t args = {
        .pci_init.mmio_aperature_size = 0, /* Disable the virtual PCI bus */
        .num_vcpus = 1,
        .num_guest_ram_regions = 1,
        .guest_ram_regions = { (struct guest_ram_region) {
            .gpa_start = GUEST_RAM_START_GPA, .size = GUEST_RAM_SIZE, .vmm_vaddr = (void *)guest_ram_vaddr } }
    };
    bool success = guest_init(args);
    if (!success) {
        LOG_VMM_ERR("Failed to initialise guest\n");
        return;
    }

    if (!fault_register_vm_exception_handler(SIGNER_DOORBELL_GPA, SIGNER_DOORBELL_SIZE, signer_doorbell, NULL)) {
        LOG_VMM_ERR("Failed to register signer doorbell\n");
        return;
    }
    if (!fault_register_vm_exception_handler(SIGNER_REVIEW_GPA, SIGNER_REVIEW_SIZE, signer_review_fault, NULL)) {
        LOG_VMM_ERR("Failed to register signer review protection\n");
        return;
    }
    if (!fault_register_vm_exception_handler(GUEST_UART_GPA, GUEST_UART_SIZE, guest_uart, NULL)) {
        LOG_VMM_ERR("Failed to take the serial device away from the guest\n");
        return;
    }

    /* Place all the binaries in the right locations before starting the guest */
    size_t kernel_size = _guest_kernel_image_end - _guest_kernel_image;
    size_t initrd_size = _guest_initrd_image_end - _guest_initrd_image;

    if (!kernel_size) {
        LOG_VMM_ERR("Kernel image is empty\n");
        return;
    }
    if (!initrd_size) {
        LOG_VMM_ERR("Initial ramdisk image is empty\n");
        return;
    }

    size_t dtb_size = _guest_dtb_image_end - _guest_dtb_image;
    if (!dtb_size) {
        LOG_VMM_ERR("DTB image is empty\n");
        return;
    }

    uintptr_t kernel_pc = linux_setup_images(GUEST_RAM_START_GPA, (uintptr_t)_guest_kernel_image, kernel_size,
                                             (uintptr_t)_guest_dtb_image, GUEST_DTB_GPA, dtb_size,
                                             (uintptr_t)_guest_initrd_image, GUEST_INIT_RAM_DISK_GPA, initrd_size);
    if (!kernel_pc) {
        LOG_VMM_ERR("Failed to initialise guest images\n");
        return;
    }

    success = virq_register_passthrough(ARM_GIC_IRQ_ROUTE(GUEST_BOOT_VCPU_ID, SERIAL_IRQ), SERIAL_IRQ_CH);
    assert(success);
    /* Finally start the guest */
    guest_start(kernel_pc, GUEST_DTB_GPA, GUEST_INIT_RAM_DISK_GPA);
}

void notified(microkit_channel ch)
{
    switch (ch) {
    case CHECK_RECEIVE_CH:
        microkit_dbg_puts("VMM|event loop active after guest suspension\n");
        break;
    case SERIAL_IRQ_CH: {
        bool success = virq_handle_passthrough(ch);
        if (!success) {
            LOG_VMM_ERR("Serial IRQ dropped\n");
        }
        break;
    }
    case SIGNER_CH:
        LOG_VMM("signer compartment finished a review\n");
        break;
    default:
        printf("Unexpected channel, ch: 0x%x\n", ch);
    }
}

/*
 * The primary purpose of the VMM after initialisation is to act as a fault-handler.
 * Whenever our guest causes an exception, it gets delivered to this entry point for
 * the VMM to handle.
 */
seL4_Bool fault(microkit_child child, microkit_msginfo msginfo, microkit_msginfo *reply_msginfo)
{
    bool success = fault_handle(child, msginfo);
    if (success) {
        /* Now that we have handled the fault successfully, we reply to it so
         * that the guest can resume execution. */
        *reply_msginfo = microkit_msginfo_new(0, 0);
        return seL4_True;
    }

    return seL4_False;
}
