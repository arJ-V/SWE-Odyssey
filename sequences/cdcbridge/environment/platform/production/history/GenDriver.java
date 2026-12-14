import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.Arrays;

/**
 * The production generator's handle on the base release's cdcctl (SEQUENCE.md 2.5): one JVM that
 * runs cdcctl command lines read from stdin, so two and a half years of nightly syncs and dumps do
 * not each pay a JVM start. A line is tab-separated arguments, optionally prefixed by `@<instant>`
 * (the simulated time, through cdcctl's pinned clock). After each command: `__RC__ <exit code>`.
 */
public class GenDriver {
    public static void main(String[] argv) throws Exception {
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
        String line;
        while ((line = in.readLine()) != null) {
            if (line.isEmpty()) continue;
            String[] parts = line.split("\t");
            int start = 0;
            if (parts[0].startsWith("@")) {
                System.setProperty("cdc.now", parts[0].substring(1));
                start = 1;
            }
            int rc;
            try {
                rc = com.fernbrook.cdc.cli.Cli.run(Arrays.copyOfRange(parts, start, parts.length));
            } catch (Throwable t) {
                t.printStackTrace();
                rc = 99;
            }
            System.out.println("__RC__ " + rc);
            System.out.flush();
        }
    }
}
