package @PACKAGE@;

import java.io.File;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.regex.Pattern;

/** A common Forge .cfg adapter for flat boolean categories. Reject formats we cannot preserve. */
public final class ForgeConfig {
    private static final int MAX_BYTES = 256 * 1024;
    private static final Pattern NAME = Pattern.compile("[A-Za-z0-9_-]+");
    private static final Pattern CATEGORY = Pattern.compile("([A-Za-z0-9_-]+)\\s*\\{");
    private static final Pattern PROPERTY = Pattern.compile("B:([A-Za-z0-9_-]+)\\s*=\\s*(.*)");
    private record Property(String value, String comment) {}
    private final Path path;
    private final Map<String, Map<String, Property>> categories = new TreeMap<>();

    public ForgeConfig(File file) {
        path = file.toPath().toAbsolutePath();
        if (Files.notExists(path)) return;
        try {
            if (!Files.isRegularFile(path) || Files.isSymbolicLink(path) || Files.size(path) > MAX_BYTES) {
                throw unsupported();
            }
            Map<String, Property> properties = null;
            StringBuilder comments = new StringBuilder();
            final byte[] data;
            try (var stream = Files.newInputStream(path)) { data = stream.readNBytes(MAX_BYTES + 1); }
            if (data.length > MAX_BYTES) throw unsupported();
            for (String part : StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(data)).toString().lines().toList()) {
                final String line = part.strip().replaceFirst("^\\uFEFF", "");
                final var heading = CATEGORY.matcher(line);
                final var prop = PROPERTY.matcher(line);
                if (line.isEmpty()) continue;
                if (line.startsWith("#")) {
                    if (properties != null) comments.append(line.substring(1).stripLeading()).append('\n');
                } else if (properties == null && heading.matches()) {
                    properties = new TreeMap<>();
                    if (categories.putIfAbsent(heading.group(1).toLowerCase(Locale.ROOT), properties) != null) throw unsupported();
                } else if (properties != null && line.equals("}")) {
                    properties = null;
                    comments.setLength(0);
                } else if (properties != null && prop.matches()) {
                    if (properties.putIfAbsent(prop.group(1), new Property(prop.group(2), comments.toString().stripTrailing())) != null) {
                        throw unsupported();
                    }
                    comments.setLength(0);
                } else {
                    throw unsupported();
                }
            }
            if (properties != null) throw unsupported();
        } catch (IOException failure) {
            throw new UncheckedIOException("Cannot read legacy configuration " + path, failure);
        }
    }

    private IllegalArgumentException unsupported() {
        return new IllegalArgumentException("Only flat Forge boolean .cfg categories are supported; no changes made to " + path);
    }

    public boolean getBoolean(String key, String category, boolean fallback, String comment) {
        if (!NAME.matcher(key).matches() || !NAME.matcher(category).matches()) throw unsupported();
        var properties = categories.computeIfAbsent(category.toLowerCase(Locale.ROOT), k -> new TreeMap<>());
        var property = properties.get(key);
        String value = property == null ? "" : property.value;
        if (!value.equalsIgnoreCase("true") && !value.equalsIgnoreCase("false")) value = Boolean.toString(fallback);
        properties.put(key, new Property(value, comment + " [default: " + fallback + "]"));
        return Boolean.parseBoolean(value);
    }

    public void save() {
        final String eol = System.lineSeparator();
        final StringBuilder text = new StringBuilder("# Configuration file").append(eol).append(eol);
        categories.forEach((category, properties) -> {
            text.append(category).append(" {").append(eol);
            boolean first = true;
            for (var row : properties.entrySet()) {
                if (!first && !row.getValue().comment.isEmpty()) text.append(eol);
                first = false;
                if (!row.getValue().comment.isEmpty()) {
                    for (String line : row.getValue().comment.split("\\R")) text.append("    # ").append(line).append(eol);
                }
                text.append("    B:").append(row.getKey()).append('=').append(row.getValue().value).append(eol);
            }
            text.append('}').append(eol).append(eol).append(eol);
        });
        try {
            final byte[] data = text.toString().getBytes(StandardCharsets.UTF_8);
            if (Files.isSymbolicLink(path) || data.length > MAX_BYTES) throw unsupported();
            Files.createDirectories(path.getParent());
            final Path temp = Files.createTempFile(path.getParent(), ".mcmodup-", ".cfg");
            try {
                Files.write(temp, data);
                try {
                    Files.move(temp, path, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
                } catch (AtomicMoveNotSupportedException unavailable) {
                    Files.move(temp, path, StandardCopyOption.REPLACE_EXISTING);
                }
            } finally {
                Files.deleteIfExists(temp);
            }
        } catch (IOException failure) {
            throw new UncheckedIOException("Cannot save legacy configuration " + path, failure);
        }
    }
}
