import java.nio.file.*;
import java.net.*;
import java.sql.*;
import java.util.*;
import java.util.jar.*;

// Usa il driver PostgreSQL già incluso nella stessa immagine ThingsBoard.
public final class SchemaCheck {
    public static void main(String[] args) throws Exception {
        Path tmp = Files.createTempFile("tesina-pg", ".jar");
        try (JarFile fat = new JarFile("/usr/share/thingsboard/bin/thingsboard.jar")) {
            JarEntry dep = fat.stream().filter(e -> e.getName().matches("BOOT-INF/lib/postgresql-[^/]+\\.jar"))
                .findFirst().orElseThrow(() -> new IllegalStateException("Driver PostgreSQL assente"));
            try (java.io.InputStream in = fat.getInputStream(dep)) { Files.copy(in, tmp, StandardCopyOption.REPLACE_EXISTING); }
        }
        try (URLClassLoader loader = new URLClassLoader(new URL[] {tmp.toUri().toURL()})) {
            Driver driver = (Driver)Class.forName("org.postgresql.Driver", true, loader).getConstructor().newInstance();
            Properties p = new Properties();
            p.setProperty("user", System.getenv("SPRING_DATASOURCE_USERNAME"));
            p.setProperty("password", System.getenv("SPRING_DATASOURCE_PASSWORD"));
            p.setProperty("connectTimeout","6"); p.setProperty("socketTimeout","10");
            String url=System.getenv("SPRING_DATASOURCE_URL");
            if (args.length == 1 && "telemetry".equals(args[0])) {
                monitorTelemetry(driver, url, p);
                return;
            }
            for (int attempt=1; attempt<=100; ++attempt) {
                try (Connection db=driver.connect(url,p); Statement s=db.createStatement()) {
                    try (ResultSet rs=s.executeQuery("select case when to_regclass('public.tb_user') is not null then 'existing' when not exists (select from pg_tables where schemaname='public') then 'empty' else 'partial' end")) {
                        rs.next();
                        if ("empty".equals(rs.getString(1))) {System.out.println("install"); return;}
                        if (!"existing".equals(rs.getString(1))) throw new IllegalStateException("Schema parziale: controllare il database");
                    }
                    try (ResultSet rs=s.executeQuery("select count(*) from tb_user where authority='SYS_ADMIN'")) {
                        rs.next(); if (rs.getInt(1)<1) throw new IllegalStateException("Schema parziale: amministratore assente");
                    }
                    System.out.println("ready"); return;
                } catch (SQLException e) {
                    if(attempt==1 || attempt%6==0) System.err.println("PostgreSQL in attesa; SQLSTATE="+e.getSQLState());
                    if (attempt==100) throw new IllegalStateException("Connessione o schema PostgreSQL non disponibile");
                    Thread.sleep(10000);
                }
            }
        } finally { Files.deleteIfExists(tmp); }
    }

    private static void monitorTelemetry(Driver driver, String url, Properties props)
            throws InterruptedException {
        String sql = "SELECT coalesce(max(t.ts),0) FROM public.ts_kv_latest t "
            + "JOIN public.device d ON d.id=t.entity_id "
            + "JOIN public.key_dictionary k ON k.key_id=t.key "
            + "WHERE d.name LIKE 'AMTS-%' AND k.key='latitude'";
        while (true) {
            try (Connection db = driver.connect(url, props)) {
                db.setReadOnly(true);
                try (Statement query = db.createStatement()) {
                    query.setQueryTimeout(5);
                    try (ResultSet rs = query.executeQuery(sql)) {
                        rs.next();
                        System.out.println("AMTS_GPS " + System.currentTimeMillis()/1000
                            + " " + rs.getLong(1)/1000);
                    }
                }
            } catch (SQLException e) {
                System.err.println("Controllo GPS non disponibile, SQLSTATE=" + e.getSQLState());
            }
            Thread.sleep(120000);
        }
    }
}
