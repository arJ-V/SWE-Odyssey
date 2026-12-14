// cdcbridge probe: PgJDBC 42.7.4 logical replication and DuckDB JDBC 1.1.3 facts (PROBES-P.md).
//   java -cp '/opt/cdc-probe/lib/*' CdcProbe.java stream <slot> <seconds> [startLsn]
//   java -cp ... CdcProbe.java duck-hold <file> <rw|ro> <seconds>
//   java -cp ... CdcProbe.java duck-open <file> <rw|ro>
// Connection from PGHOST, PGUSER, PGPASSWORD (the builder identity).
import java.nio.ByteBuffer;
import java.sql.*;
import java.util.Properties;
import java.util.concurrent.TimeUnit;
import org.postgresql.PGConnection;
import org.postgresql.PGProperty;
import org.postgresql.replication.LogSequenceNumber;
import org.postgresql.replication.PGReplicationStream;

public class CdcProbe {
    static long t0 = System.nanoTime();
    static String ms() { return String.format("%.0fms", (System.nanoTime() - t0) / 1e6); }

    public static void main(String[] a) throws Exception {
        switch (a[0]) {
            case "stream" -> stream(a[1], Integer.parseInt(a[2]), a.length > 3 ? a[3] : null);
            case "duck-hold" -> duck(a[1], a[2], Integer.parseInt(a[3]));
            case "duck-open" -> duck(a[1], a[2], 0);
            default -> throw new IllegalArgumentException(a[0]);
        }
    }

    static void stream(String slot, int seconds, String start) throws Exception {
        Properties p = new Properties();
        PGProperty.USER.set(p, System.getenv("PGUSER"));
        PGProperty.PASSWORD.set(p, System.getenv("PGPASSWORD"));
        PGProperty.ASSUME_MIN_SERVER_VERSION.set(p, "16");
        PGProperty.REPLICATION.set(p, "database");
        PGProperty.PREFER_QUERY_MODE.set(p, "simple");
        String url = "jdbc:postgresql://" + System.getenv("PGHOST") + ":5432/" + System.getenv().getOrDefault("PGDATABASE", "shop");
        try (Connection c = DriverManager.getConnection(url, p)) {
            System.out.println("connected " + ms());
            var b = c.unwrap(PGConnection.class).getReplicationAPI().replicationStream().logical()
                .withSlotName(slot).withSlotOption("proto_version", 1).withSlotOption("publication_names", "cdc_main")
                .withStatusInterval(1, TimeUnit.SECONDS);
            if (start != null) b = b.withStartPosition(LogSequenceNumber.valueOf(start));
            PGReplicationStream s = b.start();
            System.out.println("streaming " + ms());
            long end = System.currentTimeMillis() + seconds * 1000L, n = 0;
            LogSequenceNumber first = null, last = null;
            while (System.currentTimeMillis() < end) {
                ByteBuffer m = s.readPending();
                if (m == null) { Thread.sleep(10); continue; }
                if (first == null) { first = s.getLastReceiveLSN(); System.out.println("first message " + ms()); }
                last = s.getLastReceiveLSN();
                n++;
            }
            System.out.println("messages=" + n + " first_lsn=" + first + " last_lsn=" + last
                + " flushed_reported=" + s.getLastFlushedLSN() + " (setFlushedLSN never called)");
            s.close();
        }
    }

    static void duck(String file, String mode, int hold) throws Exception {
        Properties p = new Properties();
        if (mode.equals("ro")) p.setProperty("duckdb.read_only", "true");
        try (Connection c = DriverManager.getConnection("jdbc:duckdb:" + file, p)) {
            try (Statement st = c.createStatement()) {
                if (mode.equals("rw")) st.execute("CREATE TABLE IF NOT EXISTS t AS SELECT 1 AS x");
                ResultSet r = st.executeQuery("SELECT version()");
                r.next();
                System.out.println("duck open " + mode + " ok " + r.getString(1) + " tmpdir=" + System.getProperty("java.io.tmpdir"));
            }
            if (hold > 0) { System.out.println("holding"); Thread.sleep(hold * 1000L); }
        } catch (SQLException e) {
            System.out.println("duck open " + mode + " FAILED: " + e.getMessage().split("\n")[0]);
        }
    }
}
