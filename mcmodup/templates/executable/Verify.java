import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.jar.JarFile;
import java.util.zip.ZipFile;
import org.objectweb.asm.*;

/** Check the actual emitted instructions against class headers, without loading the mod. */
final class Verify extends ClassVisitor {
    private static final int API = Opcodes.ASM9;
    private record Member(String name, String desc, boolean method) {}
    private record Declaration(String owner, int flags) {}

    private static final class Header extends ClassVisitor {
        String parent;
        int access;
        String[] interfaces;
        final Map<Member, Integer> members = new HashMap<>();
        Header(ClassReader reader) {
            super(API);
            reader.accept(this, ClassReader.SKIP_CODE | ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
        }
        @Override public void visit(int version, int flags, String name, String signature, String parent, String[] interfaces) {
            this.parent = parent;
            this.access = flags;
            this.interfaces = interfaces;
        }
        @Override public MethodVisitor visitMethod(int flags, String name, String desc, String sig, String[] exceptions) {
            members.put(new Member(name, desc, true), flags);
            return null;
        }
        @Override public FieldVisitor visitField(int flags, String name, String desc, String sig, Object value) {
            members.put(new Member(name, desc, false), flags);
            return null;
        }
    }

    private static final class Headers implements AutoCloseable {
        final Path classes;
        final List<JarFile> jars = new ArrayList<>();
        final Map<String, Header> cache = new HashMap<>();
        Headers(Path classes) { this.classes = classes; }
        @Override public void close() throws IOException {
            for (JarFile jar : jars) jar.close();
        }
        ClassReader external(String name) throws IOException {
            final String member = name + ".class";
            try (InputStream stream = ClassLoader.getPlatformClassLoader().getResourceAsStream(member)) {
                if (stream != null) return new ClassReader(stream);
            }
            ClassReader result = null;
            boolean fromPatch = false;
            for (int i = 0; i < jars.size(); i++) {
                final JarFile jar = jars.get(i);
                final var entry = jar.getJarEntry(member);
                if (entry == null) continue;
                // The caller passes the stock sparse overlay, then the vanilla game JAR.
                if (i == 1 && fromPatch && name.startsWith("net/minecraft/")) continue;
                if (result != null) throw new IllegalArgumentException("ambiguous target platform class " + name);
                try (InputStream stream = jar.getInputStream(entry)) { result = new ClassReader(stream); }
                fromPatch = i == 0;
            }
            return result;
        }
        Header get(String name) {
            return cache.computeIfAbsent(name, key -> {
                try {
                    final Path path = classes.resolve(key + ".class").normalize();
                    if (!path.startsWith(classes)) throw new IllegalArgumentException("invalid class name " + key);
                    final ClassReader platform = external(key);
                    final boolean local = Files.isRegularFile(path);
                    if (local && platform != null) throw new IllegalArgumentException("original class shadows target platform class " + key);
                    final ClassReader reader = local ? new ClassReader(Files.readAllBytes(path)) : platform;
                    if (reader == null || !reader.getClassName().equals(key)) throw new IllegalArgumentException("class missing on target " + key);
                    return new Header(reader);
                } catch (IOException error) {
                    throw new IllegalArgumentException("could not read declaration of " + key, error);
                }
            });
        }
        Declaration resolve(String owner, Member member, Set<String> visited) {
            if (owner == null || !visited.add(owner)) return null;
            final Header header = get(owner);
            final Integer flags = header.members.get(member);
            if (flags != null) return new Declaration(owner, flags);
            if (member.name.equals("<init>") || member.name.equals("<clinit>")) return null;
            if (member.method) {
                final Declaration match = resolve(header.parent, member, visited);
                if (match != null) return match;
            }
            for (String itf : header.interfaces) {
                final Declaration match = resolve(itf, member, visited);
                if (match != null) return match;
            }
            return member.method ? null : resolve(header.parent, member, visited);
        }
    }

    private final Headers headers;
    private final String caller;
    Verify(Headers headers, String caller) { super(API); this.headers = headers; this.caller = caller; }

    private String pkg(String owner) { return owner.substring(0, owner.lastIndexOf('/') + 1); }
    private void type(Type type) {
        switch (type.getSort()) {
            case Type.METHOD -> {
                for (Type argument : type.getArgumentTypes()) type(argument);
                type(type.getReturnType());
            }
            case Type.ARRAY -> type(type.getElementType());
            case Type.OBJECT -> owner(type.getInternalName());
            default -> { }
        }
    }
    private Header owner(String name) {
        if (name == null) return null;
        if (name.startsWith("[")) { type(Type.getType(name)); return null; }
        final Header header = headers.get(name);
        if ((header.access & Opcodes.ACC_PUBLIC) == 0 && !pkg(name).equals(pkg(caller))) {
            throw new IllegalArgumentException("class is not accessible on target " + name);
        }
        return header;
    }
    private boolean subclassOf(String ancestor) {
        final Set<String> seen = new HashSet<>();
        for (String current = caller; current != null && seen.add(current); current = headers.get(current).parent) {
            if (ancestor.equals(current)) return true;
        }
        return false;
    }
    private void access(String name, String member, String desc, boolean method, boolean isStatic, boolean isInterface) {
        final Header header = owner(name);
        type(Type.getType(desc));
        if (header == null && method && !isStatic && !isInterface && member.equals("clone") && desc.equals("()Ljava/lang/Object;")) return;
        final String label = name + "#" + member + desc;
        if (header == null || (method && isInterface != ((header.access & Opcodes.ACC_INTERFACE) != 0))) {
            throw new IllegalArgumentException("class/interface invocation mismatch on target " + label);
        }
        final Declaration declaration = headers.resolve(name, new Member(member, desc, method), new HashSet<>());
        if (declaration == null) throw new IllegalArgumentException("member missing on target " + label);
        final int flags = declaration.flags;
        if (isStatic != ((flags & Opcodes.ACC_STATIC) != 0)) throw new IllegalArgumentException("static/instance mismatch on target " + label);
        if ((flags & Opcodes.ACC_PUBLIC) == 0 && !declaration.owner.equals(caller) &&
                ((flags & Opcodes.ACC_PRIVATE) != 0 || (!pkg(declaration.owner).equals(pkg(caller)) &&
                ((flags & Opcodes.ACC_PROTECTED) == 0 || !subclassOf(declaration.owner))))) {
            throw new IllegalArgumentException("member is not accessible on target " + label);
        }
    }
    private void value(Object value) {
        if (value instanceof Type type) type(type);
        if (value instanceof Handle handle) {
            final int tag = handle.getTag();
            if (tag < Opcodes.H_GETFIELD || tag > Opcodes.H_INVOKEINTERFACE) throw new IllegalArgumentException("unknown method handle kind " + tag);
            access(handle.getOwner(), handle.getName(), handle.getDesc(), tag >= Opcodes.H_INVOKEVIRTUAL,
                    tag == Opcodes.H_GETSTATIC || tag == Opcodes.H_PUTSTATIC || tag == Opcodes.H_INVOKESTATIC, handle.isInterface());
        }
        if (value instanceof ConstantDynamic) throw new IllegalArgumentException("constant-dynamic isn't a legacy JVM instruction");
    }
    @Override public void visit(int version, int flags, String name, String sig, String parent, String[] interfaces) {
        owner(name);
        owner(parent);
        for (String itf : interfaces) owner(itf);
    }
    @Override public void visitAttribute(Attribute attr) { throw new IllegalArgumentException("opaque class attribute " + attr.type); }
    @Override public FieldVisitor visitField(int flags, String name, String desc, String sig, Object constant) {
        type(Type.getType(desc));
        value(constant);
        return new FieldVisitor(API) {
            @Override public void visitAttribute(Attribute attr) { throw new IllegalArgumentException("opaque field attribute " + attr.type); }
        };
    }
    @Override public MethodVisitor visitMethod(int flags, String name, String desc, String sig, String[] exceptions) {
        type(Type.getMethodType(desc));
        if (exceptions != null) for (String exception : exceptions) owner(exception);
        return new MethodVisitor(API) {
            @Override public void visitAttribute(Attribute attr) { throw new IllegalArgumentException("opaque method attribute " + attr.type); }
            @Override public void visitTypeInsn(int op, String name) { owner(name); }
            @Override public void visitMultiANewArrayInsn(String desc, int dims) { type(Type.getType(desc)); }
            @Override public void visitTryCatchBlock(Label start, Label end, Label handler, String name) { owner(name); }
            @Override public void visitFieldInsn(int op, String owner, String name, String desc) {
                access(owner, name, desc, false, op == Opcodes.GETSTATIC || op == Opcodes.PUTSTATIC, false);
            }
            @Override public void visitMethodInsn(int op, String owner, String name, String desc, boolean itf) {
                access(owner, name, desc, true, op == Opcodes.INVOKESTATIC, itf);
            }
            @Override public void visitInvokeDynamicInsn(String name, String desc, Handle boot, Object... arguments) {
                if (!boot.getOwner().equals("java/lang/invoke/LambdaMetafactory") ||
                        !(boot.getName().equals("metafactory") || boot.getName().equals("altMetafactory"))) {
                    throw new IllegalArgumentException("unsupported bootstrap method " + boot);
                }
                type(Type.getMethodType(desc));
                value(boot);
                for (Object argument : arguments) value(argument);
            }
            @Override public void visitLdcInsn(Object constant) { value(constant); }
        };
    }
    public static void main(String[] args) throws Exception {
        final Path linked = Path.of(args[0]);
        final String bridge = args[1];
        try (Headers headers = new Headers(linked); var paths = Files.walk(linked)) {
            for (int i = 2; i < args.length; i++) {
                headers.jars.add(new JarFile(Path.of(args[i]).toFile(), false, ZipFile.OPEN_READ, Runtime.version()));
            }
            for (Path path : paths.filter(p -> p.toString().endsWith(".class")).sorted().toList()) {
                final ClassReader reader = new ClassReader(Files.readAllBytes(path));
                if (reader.getClassName().startsWith(bridge)) continue; // checked by javac and the bridge ABI check
                try {
                    reader.accept(new Verify(headers, reader.getClassName()), ClassReader.SKIP_DEBUG);
                } catch (IllegalArgumentException failure) {
                    throw new IllegalArgumentException(reader.getClassName() + ": " + failure.getMessage(), failure);
                }
            }
        }
    }
}
