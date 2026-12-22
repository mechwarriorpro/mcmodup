import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.commons.ClassRemapper;
import org.objectweb.asm.commons.MethodRemapper;
import org.objectweb.asm.commons.Remapper;

/** Offline relinker. The input directory is data, never on the Java class path. */
final class Relink {
    public static void main(String[] args) throws Exception {
        final Path input = Path.of(args[0]), output = Path.of(args[1]);
        final Map<String, String> types = new HashMap<>(), members = new HashMap<>();
        final Map<String, String[]> delegates = new HashMap<>();
        final Set<String> originals = new HashSet<>(), platform = new HashSet<>();
        for (String line : Files.readAllLines(Path.of(args[2]))) {
            final String[] columns = line.split("\t");
            switch (columns[0]) {
                case "type" -> types.put(columns[1], columns[2]);
                case "member" -> members.put(columns[1], columns[2]);
                case "delegate" -> delegates.put(columns[1], new String[] {columns[2], columns[3], columns[4]});
                case "original" -> originals.add(columns[1]);
                case "platform" -> platform.add(columns[1]);
                default -> throw new IllegalArgumentException("Unknown binding kind");
            }
        }
        final Remapper remapper = new Remapper() {
            @Override public String map(String owner) {
                if (types.containsKey(owner)) return types.get(owner);
                if (originals.contains(owner) || platform.contains(owner)) return owner;
                throw new IllegalArgumentException("No executable binding for type " + owner);
            }

            private String member(String owner, String name, String descriptor, String separator) {
                if (types.containsKey(owner)) {
                    String key = owner + "#" + name + separator + descriptor;
                    String replacement = members.get(key);
                    if (replacement == null) throw new IllegalArgumentException("No executable binding for " + key);
                    return replacement;
                }
                return name;
            }

            @Override public String mapMethodName(String owner, String name, String descriptor) {
                if (delegates.containsKey(owner + "#" + name + descriptor)) {
                    throw new IllegalArgumentException("Cannot use an invocation delegate as a method handle: " + owner + "#" + name + descriptor);
                }
                return member(owner, name, descriptor, "");
            }

            @Override public String mapFieldName(String owner, String name, String descriptor) {
                return member(owner, name, descriptor, ":");
            }
        };
        for (String owner : originals.stream().sorted().toList()) {
            try {
                final String relative = owner + ".class";
                final ClassReader reader = new ClassReader(Files.readAllBytes(input.resolve(relative)));
                if (!reader.getClassName().equals(owner)) throw new IllegalArgumentException("Class/path mismatch");
                // Rebuild the pool so obsolete owners cannot remain as unused entries. ASM
                // preserves the bodies, control flow, frames, annotations and lambda handles.
                final ClassWriter writer = new ClassWriter(0);
                reader.accept(new ClassRemapper(Opcodes.ASM9, writer, remapper) {
                    @Override protected MethodVisitor createMethodRemapper(MethodVisitor target) {
                        return new MethodRemapper(Opcodes.ASM9, target, remapper) {
                            @Override public void visitMethodInsn(int opcode, String owner, String name, String descriptor, boolean itf) {
                                final String[] delegate = delegates.get(owner + "#" + name + descriptor);
                                if (delegate == null) {
                                    super.visitMethodInsn(opcode, owner, name, descriptor, itf);
                                } else {
                                    if (opcode != Opcodes.INVOKEINTERFACE || !itf) {
                                        throw new IllegalArgumentException("Expected interface invocation for " + owner + "#" + name + descriptor);
                                    }
                                    mv.visitMethodInsn(Opcodes.INVOKESTATIC, delegate[0], delegate[1], delegate[2], false);
                                }
                            }
                        };
                    }
                }, 0);
                final Path destination = output.resolve(relative);
                Files.createDirectories(destination.getParent());
                Files.write(destination, writer.toByteArray());
            } catch (IllegalArgumentException failure) {
                throw new IllegalArgumentException(owner + ": " + failure.getMessage(), failure);
            }
        }
    }
}
