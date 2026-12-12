import java.io.InputStream;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.sql.*;
import java.util.Base64;
import java.util.Properties;
import java.util.jar.JarFile;
import java.util.jar.JarEntry;

public class FleetRead {
    public static void main(String[] args) throws Exception {
        Path tmp = Files.createTempFile("fleet-jdbc", ".jar");
        try (JarFile fat = new JarFile("/usr/share/thingsboard/bin/thingsboard.jar")) {
            JarEntry dep = fat.stream().filter(e -> e.getName().matches("BOOT-INF/lib/postgresql-[^/]+\\.jar"))
                .findFirst().orElseThrow(() -> new IllegalStateException("Driver PostgreSQL assente"));
            try (InputStream in = fat.getInputStream(dep)) {
                Files.copy(in, tmp, StandardCopyOption.REPLACE_EXISTING);
            }
            try (URLClassLoader loader = new URLClassLoader(new URL[] {tmp.toUri().toURL()})) {
                Driver driver = (Driver)Class.forName("org.postgresql.Driver", true, loader).getConstructor().newInstance();
                Properties properties = new Properties();
                properties.setProperty("user", System.getenv("SPRING_DATASOURCE_USERNAME"));
                properties.setProperty("password", System.getenv("SPRING_DATASOURCE_PASSWORD"));
                properties.setProperty("connectTimeout", "6");
                properties.setProperty("options", "-c default_transaction_read_only=on -c statement_timeout=6000");
                String sql = "WITH p AS (SELECT d.name,t.ts,"
                    + "max(t.dbl_v) FILTER(WHERE k.key='latitude') AS lat,"
                    + "max(t.dbl_v) FILTER(WHERE k.key='longitude') AS lon,"
                    + "max(t.str_v) FILTER(WHERE k.key='route_id') AS route,"
                    + "max(t.str_v) FILTER(WHERE k.key='stop_id') AS stop,"
                    + "max(t.str_v) FILTER(WHERE k.key='current_status') AS status "
                    + "FROM ts_kv t JOIN device d ON d.id=t.entity_id JOIN key_dictionary k ON k.key_id=t.key "
                    + "WHERE d.name LIKE 'AMTS-%' AND t.ts >= (extract(epoch from now())*1000)::bigint-300000 "
                    + "AND k.key IN ('latitude','longitude','route_id','stop_id','current_status') GROUP BY d.name,t.ts) "
                    + "SELECT concat_ws(chr(9),name,ts,lat,lon,coalesce(route,''),coalesce(stop,''),coalesce(status,'')) "
                    + "FROM p WHERE lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180 ORDER BY name,ts DESC";
                try (Connection db = driver.connect(System.getenv("SPRING_DATASOURCE_URL"), properties);
                     Statement stmt = db.createStatement(); ResultSet result = stmt.executeQuery(sql)) {
                    StringBuilder payload = new StringBuilder();
                    while (result.next()) payload.append(result.getString(1)).append('\n');
                    System.out.println("FLEET_BEGIN");
                    String encoded = Base64.getEncoder().encodeToString(payload.toString().getBytes("UTF-8"));
                    for (int i = 0; i < encoded.length(); i += 512)
                        System.out.println(encoded.substring(i, Math.min(i + 512, encoded.length())));
                    System.out.println("FLEET_END");
                }
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }
}
