package org.devman.fieldops;

import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbManager;
import android.os.Build;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

/**
 * Pure-Java Android USB-C OTG Serial Driver supporting:
 *   1. Standard CDC-ACM & Espressif Native USB-JTAG/CDC (303a:1001: T-Dongle-S3, Heltec V4, ESP32-C5-Zero)
 *      and QinHeng CH343 CDC-ACM (1a86:55d3: Waveshare ESP32-C5-WIFI6-KIT)
 *   2. QinHeng CH340/CH341 Vendor UART (1a86:7523: ESP32 CYD 2.8" Touch)
 *   3. Silicon Labs CP210x Vendor UART (10c4:ea60)
 *   4. Rooted Kali NetHunter /dev/ttyACM* & /dev/ttyUSB* fallback
 *
 * Never toggles a reset pulse on DTR/RTS so attached ESP32/LoRa boards continue running uninterrupted.
 */
public final class OtgSerialEngine {

    public static final String ACTION_USB_PERMISSION = "org.devman.fieldops.USB_PERMISSION";

    public static final class PortSession implements AutoCloseable {
        public final UsbDeviceConnection conn;
        public final UsbInterface claimedDataIf;
        public final UsbInterface claimedCtrlIf;
        public final UsbEndpoint epIn;
        public final UsbEndpoint epOut;

        PortSession(UsbDeviceConnection conn, UsbInterface ctrlIf, UsbInterface dataIf, UsbEndpoint epIn, UsbEndpoint epOut) {
            this.conn = conn;
            this.claimedCtrlIf = ctrlIf;
            this.claimedDataIf = dataIf;
            this.epIn = epIn;
            this.epOut = epOut;
        }

        public int write(byte[] data, int timeoutMs) {
            if (epOut == null || data == null || data.length == 0) return 0;
            return conn.bulkTransfer(epOut, data, data.length, timeoutMs);
        }

        public int read(byte[] buf, int timeoutMs) {
            if (epIn == null) return -1;
            return conn.bulkTransfer(epIn, buf, buf.length, timeoutMs);
        }

        @Override
        public void close() {
            try {
                if (claimedDataIf != null) conn.releaseInterface(claimedDataIf);
            } catch (Exception ignored) {
            }
            try {
                if (claimedCtrlIf != null && claimedCtrlIf != claimedDataIf) conn.releaseInterface(claimedCtrlIf);
            } catch (Exception ignored) {
            }
            try {
                conn.close();
            } catch (Exception ignored) {
            }
        }
    }

    public static boolean ensurePermission(Context ctx, UsbDevice dev) {
        if (dev == null) return false;
        UsbManager um = (UsbManager) ctx.getSystemService(Context.USB_SERVICE);
        if (um == null) return false;
        if (um.hasPermission(dev)) return true;
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 31) {
            flags |= PendingIntent.FLAG_MUTABLE;
        }
        PendingIntent pi = PendingIntent.getBroadcast(ctx, 0, new Intent(ACTION_USB_PERMISSION), flags);
        um.requestPermission(dev, pi);
        return false;
    }

    public static PortSession open(Context ctx, UsbDevice dev, int baud) throws Exception {
        if (dev == null) throw new IllegalArgumentException("USB OTG device is not plugged in.");
        UsbManager um = (UsbManager) ctx.getSystemService(Context.USB_SERVICE);
        if (um == null) throw new IllegalStateException("UsbManager unavailable.");
        if (!um.hasPermission(dev)) {
            ensurePermission(ctx, dev);
            throw new SecurityException("USB OTG permission requested — tap OK on the Android dialog and retry.");
        }

        UsbDeviceConnection conn = um.openDevice(dev);
        if (conn == null) throw new IllegalStateException("Failed to open USB OTG device connection.");

        UsbInterface ctrlIf = null;
        UsbInterface dataIf = null;
        UsbEndpoint bulkIn = null;
        UsbEndpoint bulkOut = null;

        // Locate CDC Data / Vendor Bulk interface with BOTH Bulk IN and Bulk OUT endpoints
        for (int i = 0; i < dev.getInterfaceCount(); i++) {
            UsbInterface uif = dev.getInterface(i);
            if (uif.getInterfaceClass() == UsbConstants.USB_CLASS_COMM && ctrlIf == null) {
                ctrlIf = uif;
            }
            UsbEndpoint candIn = null;
            UsbEndpoint candOut = null;
            for (int e = 0; e < uif.getEndpointCount(); e++) {
                UsbEndpoint ep = uif.getEndpoint(e);
                if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                    if (ep.getDirection() == UsbConstants.USB_DIR_IN) candIn = ep;
                    else candOut = ep;
                }
            }
            // Prefer CDC-Data (class 10) over vendor JTAG debug interface on composite 303a:1001!
            if (candIn != null && candOut != null) {
                if (dataIf == null || uif.getInterfaceClass() == UsbConstants.USB_CLASS_CDC_DATA) {
                    dataIf = uif;
                    bulkIn = candIn;
                    bulkOut = candOut;
                }
            }
        }

        if (dataIf == null || bulkIn == null || bulkOut == null) {
            conn.close();
            throw new IllegalStateException("No USB Bulk IN/OUT serial interface found on " + dev.getDeviceName());
        }

        if (ctrlIf != null && ctrlIf != dataIf) {
            conn.claimInterface(ctrlIf, true);
        }
        if (!conn.claimInterface(dataIf, true)) {
            conn.close();
            throw new IllegalStateException("Could not claim USB OTG interface (kernel driver busy).");
        }

        int vid = dev.getVendorId();
        int pid = dev.getProductId();
        if (vid == 0x1A86 && pid == 0x7523) {
            initCh340(conn, baud);
        } else if (vid == 0x10C4) {
            initCp210x(conn, dataIf.getId(), baud);
        } else {
            initCdcAcm(conn, ctrlIf != null ? ctrlIf.getId() : dataIf.getId(), baud);
        }

        return new PortSession(conn, ctrlIf, dataIf, bulkIn, bulkOut);
    }

    private static void initCdcAcm(UsbDeviceConnection conn, int ifaceId, int baud) {
        byte[] coding = new byte[]{
                (byte) (baud & 0xFF),
                (byte) ((baud >> 8) & 0xFF),
                (byte) ((baud >> 16) & 0xFF),
                (byte) ((baud >> 24) & 0xFF),
                0, // 1 stop bit
                0, // no parity
                8  // 8 data bits
        };
        // SET_LINE_CODING (0x20) & SET_CONTROL_LINE_STATE (0x22, DTR=1 | RTS=0 -> 0x0001 non-reset)
        conn.controlTransfer(0x21, 0x20, 0, ifaceId, coding, coding.length, 300);
        conn.controlTransfer(0x21, 0x22, 0x0001, ifaceId, null, 0, 300);
    }

    private static void initCh340(UsbDeviceConnection conn, int baud) {
        // CH340 115200 8N1 vendor init (prescaler=3, factor=0xCC -> 0xCC03)
        int factor = (baud == 921600) ? 0xF307 : 0xCC03;
        conn.controlTransfer(0x40, 0xA1, 0xC29C, 0xB2B9, null, 0, 300);
        conn.controlTransfer(0x40, 0x9A, 0x1312, factor, null, 0, 300);
        conn.controlTransfer(0x40, 0x9A, 0x2518, 0x00C3, null, 0, 300);
    }

    private static void initCp210x(UsbDeviceConnection conn, int ifaceId, int baud) {
        conn.controlTransfer(0x41, 0x00, 0x0001, ifaceId, null, 0, 300);
        byte[] b = new byte[]{
                (byte) (baud & 0xFF),
                (byte) ((baud >> 8) & 0xFF),
                (byte) ((baud >> 16) & 0xFF),
                (byte) ((baud >> 24) & 0xFF)
        };
        conn.controlTransfer(0x41, 0x1E, 0, ifaceId, b, b.length, 300);
    }

    /**
     * Send an interactive command (or null to passively sniff NDJSON stream) over USB-C OTG
     * and return matching JSON line(s). Falls back to Kali NetHunter root /dev/ttyACM* if needed.
     */
    public static String queryLineOrJson(Context ctx, UsbDevice dev, String command, String expectSubstr, int timeoutMs) throws Exception {
        try (PortSession sess = open(ctx, dev, 115200)) {
            byte[] drain = new byte[1024];
            sess.read(drain, 60);

            if (command != null && !command.isEmpty()) {
                byte[] out = (command.trim() + "\n").getBytes(StandardCharsets.UTF_8);
                sess.write(out, 500);
            }

            long deadline = System.currentTimeMillis() + Math.max(800, timeoutMs);
            ByteArrayOutputStream acc = new ByteArrayOutputStream();
            byte[] buf = new byte[1024];
            while (System.currentTimeMillis() < deadline) {
                int n = sess.read(buf, 220);
                if (n > 0) {
                    acc.write(buf, 0, n);
                    String text = new String(acc.toByteArray(), StandardCharsets.UTF_8);
                    String[] lines = text.split("\\r?\\n");
                    // Only inspect complete newline-terminated lines if the buffer does not end with \n
                    boolean endsNl = text.endsWith("\n") || text.endsWith("\r");
                    int maxIdx = endsNl ? lines.length : Math.max(0, lines.length - 1);
                    for (int i = maxIdx - 1; i >= 0; i--) {
                        String s = lines[i].trim();
                        if (s.startsWith("{") && s.endsWith("}")) {
                            if (expectSubstr == null || expectSubstr.isEmpty() || s.contains(expectSubstr)) {
                                return s;
                            }
                        }
                    }
                }
            }
            String raw = new String(acc.toByteArray(), StandardCharsets.UTF_8).trim();
            if (!raw.isEmpty()) return raw;
        } catch (Exception usbErr) {
            // Fallback to rooted Kali NetHunter kernel /dev/ttyACM0 or /dev/ttyUSB0
            if (NetHunterRootBridge.isRootAvailableQuick()) {
                String rootOut = NetHunterRootBridge.queryKernelSerial(command, expectSubstr, Math.max(2, timeoutMs / 1000));
                if (rootOut != null && !rootOut.isEmpty()) {
                    return rootOut;
                }
            }
            throw usbErr;
        }
        return "{\"ok\":false,\"error\":\"Timeout waiting for OTG serial JSON\"}";
    }
}
