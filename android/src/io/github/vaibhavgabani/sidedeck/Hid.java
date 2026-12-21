package io.github.vaibhavgabani.sidedeck;

import android.system.Os;
import android.system.OsConstants;
import java.io.DataInputStream;
import java.io.FileDescriptor;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/**
 * Started by the laptop through ADB (not by the app): creates a virtual keyboard and mouse and feeds it the
 * reports that arrive on standard input. It disappears when the laptop closes the connection.
 */
public final class Hid {
    private static final int CREATE2 = 11, INPUT2 = 12;

    public static void main(String[] a) {
        try {
            DataInputStream in = new DataInputStream(System.in);
            byte[] map = new byte[in.readUnsignedShort()];
            in.readFully(map);
            FileDescriptor fd = Os.open("/dev/uhid", OsConstants.O_RDWR, 0);
            ByteBuffer b = ByteBuffer.allocate(4 + 128 + 64 + 64 + 2 + 2 + 16 + map.length).order(ByteOrder.nativeOrder());
            b.putInt(CREATE2);
            b.put("SideDeck".getBytes("US-ASCII"));
            b.position(4 + 128 + 64 + 64);
            b.putShort((short) map.length).putShort((short) 3);         // 3 = USB
            b.putInt(0x1d6b).putInt(0x0104).putInt(1).putInt(0).put(map);
            Os.write(fd, b.array(), 0, b.capacity());
            System.out.println("ready");
            while (true) {
                int n = in.readUnsignedShort();
                ByteBuffer e = ByteBuffer.allocate(6 + n).order(ByteOrder.nativeOrder());
                e.putInt(INPUT2).putShort((short) n);
                in.readFully(e.array(), 6, n);
                Os.write(fd, e.array(), 0, 6 + n);
            }
        } catch (java.io.EOFException e) {
            System.exit(0);
        } catch (Throwable e) {
            System.out.println("failed " + e);
            System.exit(1);
        }
    }
}
