package org.devman.fieldops;

import android.content.Context;
import android.hardware.usb.UsbDevice;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;

/**
 * Standalone Pure-Java 915 MHz LoRa Meshtastic Serial Framing & Protobuf Transceiver.
 *
 * Talks directly to Heltec WiFi LoRa 32 V4 (Meshtastic v2.8.3 US 906.875 MHz LongFast)
 * over OnePlus USB-C OTG without requiring Python on Android!
 *
 * Meshtastic Serial Wire Framing:
 *   Header: [0x94, 0xC3, len_msb, len_lsb] followed by Protobuf-encoded ToRadio / FromRadio.
 *
 * Minimal Protobuf Tags (meshtastic/mesh.proto):
 *   ToRadio:
 *     field 1 (LEN): MeshPacket packet
 *     field 3 (VARINT): uint32 want_config_id
 *   FromRadio:
 *     field 2 (LEN): MeshPacket packet
 *     field 3 (LEN): MyNodeInfo my_info   (field 1 varint: my_node_num)
 *     field 4 (LEN): NodeInfo node_info   (field 1 varint: num, field 2 LEN: User, field 4 FIXED32 float: snr, field 5 FIXED32/VARINT: last_heard, field 7 VARINT: hops_away)
 *   User:
 *     field 1 (LEN): string id (!xxxxxxxx)
 *     field 2 (LEN): string long_name
 *     field 3 (LEN): string short_name
 *     field 5 (VARINT): HardwareModel hw_model
 *   MeshPacket:
 *     field 1 (FIXED32): uint32 from
 *     field 2 (FIXED32): uint32 to        (0xFFFFFFFF = ^all broadcast)
 *     field 3 (VARINT):  uint32 channel
 *     field 4 (LEN):     Data decoded     (field 1 VARINT: portnum [1=TEXT_MESSAGE_APP, 5=ROUTING_APP], field 2 LEN: payload, field 6 FIXED32: request_id)
 *     field 6 (FIXED32): uint32 id
 *     field 8 (FIXED32): float rx_snr
 *     field 9 (VARINT):  uint32 hop_limit
 *     field 10 (VARINT): bool want_ack
 *     field 12 (VARINT): int32 rx_rssi
 */
public final class MeshtasticWireCodec {

    private static final int MAGIC_0 = 0x94;
    private static final int MAGIC_1 = 0xC3;
    private static final int PORTNUM_TEXT_MESSAGE_APP = 1;
    private static final int PORTNUM_ROUTING_APP = 5;

    public static final class LoRaNode {
        public long num;
        public String nodeId = "";
        public String longName = "";
        public String shortName = "";
        public float snr = Float.NaN;
        public int hopsAway = 0;
        public boolean isLocal = false;
    }

    public static final class MeshResult {
        public boolean ok;
        public long myNodeNum;
        public final Map<String, LoRaNode> nodes = new LinkedHashMap<>();
        public final List<String> rxMessages = new ArrayList<>();
        public String txSummary = "";
        public String ackStatus = "";
        public String error = "";
    }

    public static MeshResult scanNodesAndListen(Context ctx, UsbDevice heltecDev, int listenSeconds) {
        return runSession(ctx, heltecDev, null, 0xFFFFFFFFL, listenSeconds);
    }

    public static MeshResult sendTextAndListen(Context ctx, UsbDevice heltecDev, String text, String destNodeId, int listenSeconds) {
        long destNum = 0xFFFFFFFFL;
        if (destNodeId != null && destNodeId.startsWith("!") && destNodeId.length() > 1) {
            try {
                destNum = Long.parseUnsignedLong(destNodeId.substring(1), 16) & 0xFFFFFFFFL;
            } catch (NumberFormatException ignored) {
                destNum = 0xFFFFFFFFL;
            }
        }
        return runSession(ctx, heltecDev, text, destNum, listenSeconds);
    }

    private static MeshResult runSession(Context ctx, UsbDevice dev, String sendText, long destNum, int listenSeconds) {
        MeshResult res = new MeshResult();
        try (OtgSerialEngine.PortSession sess = OtgSerialEngine.open(ctx, dev, 115200)) {
            // Wake Meshtastic serial state machine with 4x 0xC3 + want_config_id request
            int cfgNonce = 0x1000 + new Random().nextInt(0x7FFF);
            byte[] wakeAndConfig = frameToRadio(encodeVarintField(3, cfgNonce));
            byte[] preamble = new byte[]{(byte) 0xC3, (byte) 0xC3, (byte) 0xC3, (byte) 0xC3};
            sess.write(preamble, 300);
            sess.write(wakeAndConfig, 500);

            long sentPacketId = -1;
            if (sendText != null && !sendText.trim().isEmpty()) {
                // Drain initial config burst for 1.2s first, then transmit LoRa text packet
                pumpFrames(sess, res, -1, 1200);
                sentPacketId = (new Random().nextInt(0x7FFFFFFE) + 1) & 0xFFFFFFFFL;
                byte[] txFrame = buildSendTextToRadio(sendText.trim(), destNum, sentPacketId);
                sess.write(txFrame, 600);
                String destLabel = (destNum == 0xFFFFFFFFL) ? "^all (LongFast 906.875 MHz)" : String.format(Locale.US, "!%08x", destNum);
                res.txSummary = "TX pkt #" + sentPacketId + " -> " + destLabel + ": \"" + sendText.trim() + "\"";
                res.ackStatus = "TX_ON_AIR_SENT (listening for routing ACK / replies)";
            }

            pumpFrames(sess, res, sentPacketId, Math.max(2000, listenSeconds * 1000));
            for (LoRaNode n : res.nodes.values()) {
                if (res.myNodeNum != 0 && n.num == res.myNodeNum) {
                    n.isLocal = true;
                }
            }
            res.ok = true;
        } catch (Exception exc) {
            // Fallback to Kali NetHunter chroot / Termux meshtastic CLI if installed
            if (NetHunterRootBridge.isRootAvailableQuick()) {
                String cliOut = NetHunterRootBridge.runMeshtasticCliFallback(sendText, destNum);
                if (cliOut != null && !cliOut.isEmpty()) {
                    res.ok = true;
                    res.txSummary = cliOut;
                    return res;
                }
            }
            res.ok = false;
            res.error = exc.getMessage() != null ? exc.getMessage() : exc.toString();
        }
        return res;
    }

    private static void pumpFrames(OtgSerialEngine.PortSession sess, MeshResult res, long trackPktId, int durationMs) {
        long end = System.currentTimeMillis() + durationMs;
        ByteArrayOutputStream ring = new ByteArrayOutputStream();
        byte[] tmp = new byte[1024];

        while (System.currentTimeMillis() < end) {
            int n = sess.read(tmp, 200);
            if (n > 0) {
                ring.write(tmp, 0, n);
                byte[] all = ring.toByteArray();
                int consumed = extractFrames(all, res, trackPktId);
                if (consumed > 0) {
                    ring.reset();
                    if (consumed < all.length) {
                        ring.write(all, consumed, all.length - consumed);
                    }
                }
            }
        }
    }

    private static int extractFrames(byte[] buf, MeshResult res, long trackPktId) {
        int pos = 0;
        while (pos + 4 <= buf.length) {
            int b0 = buf[pos] & 0xFF;
            int b1 = buf[pos + 1] & 0xFF;
            if (b0 != MAGIC_0 || b1 != MAGIC_1) {
                pos++;
                continue;
            }
            int len = ((buf[pos + 2] & 0xFF) << 8) | (buf[pos + 3] & 0xFF);
            if (len <= 0 || len > 512) {
                pos += 2;
                continue;
            }
            if (pos + 4 + len > buf.length) {
                break; // wait for rest of frame
            }
            byte[] payload = new byte[len];
            System.arraycopy(buf, pos + 4, payload, 0, len);
            parseFromRadio(payload, res, trackPktId);
            pos += 4 + len;
        }
        return pos;
    }

    private static void parseFromRadio(byte[] data, MeshResult res, long trackPktId) {
        int i = 0;
        while (i < data.length) {
            long[] tagRes = readVarint(data, i);
            if (tagRes == null) break;
            int tag = (int) tagRes[0];
            i = (int) tagRes[1];
            int fieldNum = tag >>> 3;
            int wireType = tag & 0x07;

            if (wireType == 2) {
                long[] lenRes = readVarint(data, i);
                if (lenRes == null) break;
                int subLen = (int) lenRes[0];
                i = (int) lenRes[1];
                if (subLen < 0 || i + subLen > data.length) break;
                byte[] sub = new byte[subLen];
                System.arraycopy(data, i, sub, 0, subLen);
                i += subLen;

                if (fieldNum == 3) {
                    parseMyNodeInfo(sub, res);
                } else if (fieldNum == 4) {
                    parseNodeInfo(sub, res);
                } else if (fieldNum == 2) {
                    parseMeshPacket(sub, res, trackPktId);
                }
            } else {
                i = skipWireValue(data, i, wireType);
                if (i < 0) break;
            }
        }
    }

    private static void parseMyNodeInfo(byte[] sub, MeshResult res) {
        int i = 0;
        while (i < sub.length) {
            long[] t = readVarint(sub, i);
            if (t == null) break;
            int fn = (int) (t[0] >>> 3);
            int wt = (int) (t[0] & 7);
            i = (int) t[1];
            if (fn == 1 && wt == 0) {
                long[] v = readVarint(sub, i);
                if (v == null) break;
                res.myNodeNum = v[0] & 0xFFFFFFFFL;
                i = (int) v[1];
            } else {
                i = skipWireValue(sub, i, wt);
                if (i < 0) break;
            }
        }
    }

    private static void parseNodeInfo(byte[] sub, MeshResult res) {
        LoRaNode node = new LoRaNode();
        int i = 0;
        while (i < sub.length) {
            long[] t = readVarint(sub, i);
            if (t == null) break;
            int fn = (int) (t[0] >>> 3);
            int wt = (int) (t[0] & 7);
            i = (int) t[1];
            if (fn == 1 && wt == 0) {
                long[] v = readVarint(sub, i);
                if (v == null) break;
                node.num = v[0] & 0xFFFFFFFFL;
                i = (int) v[1];
            } else if (fn == 2 && wt == 2) {
                long[] l = readVarint(sub, i);
                if (l == null) break;
                int sl = (int) l[0];
                i = (int) l[1];
                if (sl < 0 || i + sl > sub.length) break;
                byte[] u = new byte[sl];
                System.arraycopy(sub, i, u, 0, sl);
                i += sl;
                parseUser(u, node);
            } else if (fn == 4 && wt == 5 && i + 4 <= sub.length) {
                int bits = readFixed32(sub, i);
                node.snr = Float.intBitsToFloat(bits);
                i += 4;
            } else if (fn == 7 && wt == 0) {
                long[] v = readVarint(sub, i);
                if (v == null) break;
                node.hopsAway = (int) v[0];
                i = (int) v[1];
            } else {
                i = skipWireValue(sub, i, wt);
                if (i < 0) break;
            }
        }
        if (node.nodeId.isEmpty() && node.num != 0) {
            node.nodeId = String.format(Locale.US, "!%08x", node.num);
        }
        if (!node.nodeId.isEmpty()) {
            res.nodes.put(node.nodeId, node);
        }
    }

    private static void parseUser(byte[] u, LoRaNode node) {
        int i = 0;
        while (i < u.length) {
            long[] t = readVarint(u, i);
            if (t == null) break;
            int fn = (int) (t[0] >>> 3);
            int wt = (int) (t[0] & 7);
            i = (int) t[1];
            if (wt == 2) {
                long[] l = readVarint(u, i);
                if (l == null) break;
                int sl = (int) l[0];
                i = (int) l[1];
                if (sl < 0 || i + sl > u.length) break;
                String s = new String(u, i, sl, StandardCharsets.UTF_8);
                i += sl;
                if (fn == 1) node.nodeId = s;
                else if (fn == 2) node.longName = s;
                else if (fn == 3) node.shortName = s;
            } else {
                i = skipWireValue(u, i, wt);
                if (i < 0) break;
            }
        }
    }

    private static void parseMeshPacket(byte[] sub, MeshResult res, long trackPktId) {
        long fromNum = 0;
        long toNum = 0;
        float rxSnr = Float.NaN;
        int rxRssi = 0;
        byte[] decoded = null;

        int i = 0;
        while (i < sub.length) {
            long[] t = readVarint(sub, i);
            if (t == null) break;
            int fn = (int) (t[0] >>> 3);
            int wt = (int) (t[0] & 7);
            i = (int) t[1];

            if (fn == 1 && wt == 5 && i + 4 <= sub.length) {
                fromNum = readFixed32(sub, i) & 0xFFFFFFFFL;
                i += 4;
            } else if (fn == 2 && wt == 5 && i + 4 <= sub.length) {
                toNum = readFixed32(sub, i) & 0xFFFFFFFFL;
                i += 4;
            } else if (fn == 4 && wt == 2) {
                long[] l = readVarint(sub, i);
                if (l == null) break;
                int sl = (int) l[0];
                i = (int) l[1];
                if (sl < 0 || i + sl > sub.length) break;
                decoded = new byte[sl];
                System.arraycopy(sub, i, decoded, 0, sl);
                i += sl;
            } else if (fn == 8 && wt == 5 && i + 4 <= sub.length) {
                rxSnr = Float.intBitsToFloat(readFixed32(sub, i));
                i += 4;
            } else if (fn == 12 && wt == 0) {
                long[] v = readVarint(sub, i);
                if (v == null) break;
                rxRssi = (int) v[0];
                i = (int) v[1];
            } else {
                i = skipWireValue(sub, i, wt);
                if (i < 0) break;
            }
        }

        if (decoded != null) {
            int portnum = 0;
            byte[] payload = null;
            long requestId = 0;
            int j = 0;
            while (j < decoded.length) {
                long[] t = readVarint(decoded, j);
                if (t == null) break;
                int fn = (int) (t[0] >>> 3);
                int wt = (int) (t[0] & 7);
                j = (int) t[1];
                if (fn == 1 && wt == 0) {
                    long[] v = readVarint(decoded, j);
                    if (v == null) break;
                    portnum = (int) v[0];
                    j = (int) v[1];
                } else if (fn == 2 && wt == 2) {
                    long[] l = readVarint(decoded, j);
                    if (l == null) break;
                    int sl = (int) l[0];
                    j = (int) l[1];
                    if (sl < 0 || j + sl > decoded.length) break;
                    payload = new byte[sl];
                    System.arraycopy(decoded, j, payload, 0, sl);
                    j += sl;
                } else if (fn == 6 && wt == 5 && j + 4 <= decoded.length) {
                    requestId = readFixed32(decoded, j) & 0xFFFFFFFFL;
                    j += 4;
                } else {
                    j = skipWireValue(decoded, j, wt);
                    if (j < 0) break;
                }
            }

            String fromId = String.format(Locale.US, "!%08x", fromNum);
            String toId = (toNum == 0xFFFFFFFFL) ? "^all" : String.format(Locale.US, "!%08x", toNum);
            if (portnum == PORTNUM_TEXT_MESSAGE_APP && payload != null) {
                String txt = new String(payload, StandardCharsets.UTF_8);
                String snrTxt = Float.isNaN(rxSnr) ? "" : String.format(Locale.US, " [SNR %.1fdB RSSI %ddBm]", rxSnr, rxRssi);
                res.rxMessages.add("RX " + fromId + " -> " + toId + snrTxt + ": " + txt);
            } else if (portnum == PORTNUM_ROUTING_APP && trackPktId > 0 && requestId == trackPktId) {
                int errReason = parseRoutingError(payload);
                if (errReason == 0) {
                    res.ackStatus = "ACK_VERIFIED (from " + fromId + ")";
                } else {
                    res.ackStatus = "TX_SENT_NO_NEIGHBOR_ACK (code " + errReason + ")";
                }
            }
        }
    }

    private static int parseRoutingError(byte[] routingBytes) {
        if (routingBytes == null) return 0;
        int i = 0;
        while (i < routingBytes.length) {
            long[] t = readVarint(routingBytes, i);
            if (t == null) break;
            int fn = (int) (t[0] >>> 3);
            int wt = (int) (t[0] & 7);
            i = (int) t[1];
            if (fn == 3 && wt == 0) {
                long[] v = readVarint(routingBytes, i);
                return v != null ? (int) v[0] : 0;
            }
            i = skipWireValue(routingBytes, i, wt);
            if (i < 0) break;
        }
        return 0;
    }

    private static byte[] buildSendTextToRadio(String text, long destNum, long packetId) {
        byte[] utf8 = text.getBytes(StandardCharsets.UTF_8);
        // Data { portnum=1 (field 1 varint), payload=utf8 (field 2 bytes) }
        ByteArrayOutputStream dataMsg = new ByteArrayOutputStream();
        writeBytes(dataMsg, encodeVarintField(1, PORTNUM_TEXT_MESSAGE_APP));
        writeBytes(dataMsg, encodeLenField(2, utf8));

        // MeshPacket { to=destNum (field 2 fixed32), decoded=Data (field 4 len), id=packetId (field 6 fixed32), hop_limit=3 (field 9 varint), want_ack=1 (field 10 varint) }
        ByteArrayOutputStream meshPkt = new ByteArrayOutputStream();
        writeBytes(meshPkt, encodeFixed32Field(2, (int) destNum));
        writeBytes(meshPkt, encodeLenField(4, dataMsg.toByteArray()));
        writeBytes(meshPkt, encodeFixed32Field(6, (int) packetId));
        writeBytes(meshPkt, encodeVarintField(9, 3));
        writeBytes(meshPkt, encodeVarintField(10, 1));

        // ToRadio { packet = meshPkt (field 1 len) }
        byte[] toRadio = encodeLenField(1, meshPkt.toByteArray());
        return frameToRadio(toRadio);
    }

    private static byte[] frameToRadio(byte[] proto) {
        int len = proto.length;
        byte[] out = new byte[4 + len];
        out[0] = (byte) MAGIC_0;
        out[1] = (byte) MAGIC_1;
        out[2] = (byte) ((len >> 8) & 0xFF);
        out[3] = (byte) (len & 0xFF);
        System.arraycopy(proto, 0, out, 4, len);
        return out;
    }

    private static void writeBytes(ByteArrayOutputStream out, byte[] b) {
        out.write(b, 0, b.length);
    }

    private static byte[] encodeVarintField(int fieldNum, long val) {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        writeVarint(b, ((long) fieldNum << 3));
        writeVarint(b, val);
        return b.toByteArray();
    }

    private static byte[] encodeFixed32Field(int fieldNum, int val) {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        writeVarint(b, ((long) fieldNum << 3) | 5L);
        b.write(val & 0xFF);
        b.write((val >> 8) & 0xFF);
        b.write((val >> 16) & 0xFF);
        b.write((val >> 24) & 0xFF);
        return b.toByteArray();
    }

    private static byte[] encodeLenField(int fieldNum, byte[] payload) {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        writeVarint(b, ((long) fieldNum << 3) | 2L);
        writeVarint(b, payload.length);
        b.write(payload, 0, payload.length);
        return b.toByteArray();
    }

    private static void writeVarint(ByteArrayOutputStream b, long v) {
        long u = v;
        while ((u & ~0x7FL) != 0) {
            b.write((int) ((u & 0x7F) | 0x80));
            u >>>= 7;
        }
        b.write((int) (u & 0x7F));
    }

    private static long[] readVarint(byte[] buf, int offset) {
        long result = 0;
        int shift = 0;
        int pos = offset;
        while (pos < buf.length && shift < 64) {
            int b = buf[pos++] & 0xFF;
            result |= (long) (b & 0x7F) << shift;
            if ((b & 0x80) == 0) {
                return new long[]{result, pos};
            }
            shift += 7;
        }
        return null;
    }

    private static int readFixed32(byte[] buf, int pos) {
        return (buf[pos] & 0xFF)
                | ((buf[pos + 1] & 0xFF) << 8)
                | ((buf[pos + 2] & 0xFF) << 16)
                | ((buf[pos + 3] & 0xFF) << 24);
    }

    private static int skipWireValue(byte[] buf, int pos, int wt) {
        if (wt == 0) {
            long[] v = readVarint(buf, pos);
            return v != null ? (int) v[1] : -1;
        } else if (wt == 1) {
            return (pos + 8 <= buf.length) ? pos + 8 : -1;
        } else if (wt == 2) {
            long[] l = readVarint(buf, pos);
            if (l == null) return -1;
            int next = (int) l[1] + (int) l[0];
            return (l[0] >= 0 && next <= buf.length) ? next : -1;
        } else if (wt == 5) {
            return (pos + 4 <= buf.length) ? pos + 4 : -1;
        }
        return -1;
    }
}
