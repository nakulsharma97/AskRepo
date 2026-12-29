package com.askrepo.indexing;

import org.springframework.stereotype.Component;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

@Component
public class SourceFilePolicy {
    private static final Set<String> GENERATED_DIRECTORIES = Set.of(
            ".git", "node_modules", "vendor", "dist", "build", "target", "out", "coverage",
            ".next", ".nuxt", "bower_components", "pods", "generated", "__generated__"
    );
    private static final Set<String> BINARY_EXTENSIONS = Set.of(
            "png", "jpg", "jpeg", "gif", "webp", "ico", "pdf", "zip", "gz", "tar", "jar", "class",
            "exe", "dll", "so", "dylib", "woff", "woff2", "ttf", "otf", "mp3", "mp4", "mov",
            "sqlite", "db", "wasm", "bin", "7z", "rar"
    );
    private static final Pattern TOKEN = Pattern.compile(
            "(?i)(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})"
    );
    private static final Pattern PRIVATE_KEY = Pattern.compile(
            "-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    );
    private static final String SECRET_NAME =
            "(?:[A-Za-z0-9]+[_.-])*[A-Za-z0-9]*(?:api[_-]?key|apikey|access[_-]?key|secret[_-]?key"
            + "|private[_-]?key|client[_-]?secret|credentials|credential|passphrase|password|passwd"
            + "|secret|token)(?:[_-](?:value|val|text|string|str))?";
    private static final Pattern SECRET_NAME_PATTERN = Pattern.compile("(?i)" + SECRET_NAME);
    private static final Pattern QUOTED_SECRET = Pattern.compile(
            "(?i)(?<![A-Za-z0-9_])[\"']?(" + SECRET_NAME + ")"
            + "[\"']?\\s*[:=]\\s*(['\"`])([^'\"`\\r\\n]{8,})\\2");
    private static final Pattern UNQUOTED_ASSIGNMENT = Pattern.compile(
            "(?m)^\\s*(?:export\\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\\s*([:=])\\s*([^\\s'\"#(){}\\[\\];]{8,})\\s*(?:#.*)?$");
    private static final Pattern CODE_PROPERTY_REFERENCE = Pattern.compile(
            "[A-Za-z_$][A-Za-z0-9_$]*\\.(?:accessToken|password),?");

    public PathDecision evaluatePath(String path) {
        if (path == null || path.isBlank() || path.startsWith("/")
                || path.contains("\\") || hasParentSegment(path)) {
            return PathDecision.reject("INVALID_PATH");
        }
        String lowerPath = path.toLowerCase(Locale.ROOT);
        String fileName = lowerPath.substring(lowerPath.lastIndexOf('/') + 1);
        for (String part : lowerPath.split("/")) {
            if (GENERATED_DIRECTORIES.contains(part)) {
                return PathDecision.reject("GENERATED_PATH");
            }
        }
        if (fileName.startsWith(".env") || fileName.equals(".npmrc") || fileName.equals(".pypirc")
                || fileName.contains("credential") || fileName.contains("secret")
                || fileName.endsWith(".pem") || fileName.endsWith(".key")
                || fileName.equals("id_rsa") || fileName.equals("id_ed25519")) {
            return PathDecision.reject("SENSITIVE_PATH");
        }
        if (fileName.endsWith(".min.js") || fileName.endsWith(".min.css")) {
            return PathDecision.reject("GENERATED_PATH");
        }
        int dot = fileName.lastIndexOf('.');
        if (dot >= 0 && BINARY_EXTENSIONS.contains(fileName.substring(dot + 1))) {
            return PathDecision.reject("BINARY_EXTENSION");
        }
        return PathDecision.accept();
    }

    public ContentDecision evaluateContent(byte[] bytes) {
        for (byte value : bytes) {
            if (value == 0) {
                return ContentDecision.reject("BINARY_CONTENT");
            }
        }
        String content;
        try {
            content = StandardCharsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(bytes)).toString();
        } catch (CharacterCodingException exception) {
            return ContentDecision.reject("BINARY_CONTENT");
        }
        if (TOKEN.matcher(content).find() || PRIVATE_KEY.matcher(content).find()
                || containsAssignedSecret(content)) {
            return ContentDecision.reject("LIKELY_SECRET");
        }
        return ContentDecision.accept(content);
    }

    private boolean containsAssignedSecret(String content) {
        var quoted = QUOTED_SECRET.matcher(content);
        while (quoted.find()) {
            if (!isSafeCredentialMode(quoted.group(1), quoted.group(3))
                    && !isPlaceholder(quoted.group(3))) {
                return true;
            }
        }
        var unquoted = UNQUOTED_ASSIGNMENT.matcher(content);
        while (unquoted.find()) {
            String key = unquoted.group(1);
            String delimiter = unquoted.group(2);
            String value = unquoted.group(3);
            if (!SECRET_NAME_PATTERN.matcher(key).matches()) {
                continue;
            }
            if (delimiter.equals(":") && CODE_PROPERTY_REFERENCE.matcher(value).matches()) {
                continue;
            }
            if (delimiter.equals("=") && !(isEnvStyleKey(key) || key.contains("."))) {
                continue;
            }
            if (!isPlaceholder(value)) {
                return true;
            }
        }
        return false;
    }

    private boolean isSafeCredentialMode(String key, String value) {
        return key.equalsIgnoreCase("credentials")
                && Set.of("omit", "same-origin", "include").contains(value.toLowerCase(Locale.ROOT));
    }

    private boolean isEnvStyleKey(String key) {
        return key.equals(key.toUpperCase(Locale.ROOT)) && key.matches("[A-Z][A-Z0-9_]*");
    }

    private boolean isPlaceholder(String rawValue) {
        String value = rawValue.trim();
        if (value.length() < 8) {
            return true;
        }
        String lower = value.toLowerCase(Locale.ROOT);
        if (lower.startsWith("${") || lower.startsWith("{{") || lower.startsWith("$(")
                || lower.startsWith("$env:")
                || (value.startsWith("<") && value.endsWith(">"))
                || (value.startsWith("%") && value.endsWith("%"))
                || (value.startsWith("[") && value.endsWith("]"))) {
            return true;
        }
        if (value.matches("[A-Z][A-Za-z0-9]*(?:Str|String|Int|Integer|Long|Bool|Boolean)")) {
            return true;
        }
        if (lower.contains("your_") || lower.contains("your-") || lower.contains("your.")
                || lower.contains("replace-with") || lower.contains("replace_with")
                || lower.contains("replaceme") || lower.contains("change-me")
                || lower.contains("changeme") || lower.contains("placeholder")
                || lower.contains("example") || lower.contains("sample")
                || lower.contains("dummy") || lower.contains("fake") || lower.contains("mock")
                || lower.contains("not-a-secret") || lower.contains("not_a_secret")
                || lower.contains("redacted") || lower.contains("todo") || lower.contains("xxxx")) {
            return true;
        }
        if (lower.equals("password") || lower.equals("secret") || lower.equals("token")
                || lower.equals("test") || lower.equals("none") || lower.equals("null")
                || lower.equals("true") || lower.equals("false")
                || lower.equals("changeit") || lower.equals("default")) {
            return true;
        }
        return value.matches("(?i)^(?:\\*+|x+|0+|-+|_+|\\.+)$");
    }

    private boolean hasParentSegment(String path) {
        for (String part : path.split("/")) {
            if (part.equals("..") || part.equals(".")) return true;
        }
        return false;
    }

    public record PathDecision(boolean eligible, String reason) {
        static PathDecision accept() { return new PathDecision(true, null); }
        static PathDecision reject(String reason) { return new PathDecision(false, reason); }
    }

    public record ContentDecision(boolean eligible, String reason, String text) {
        static ContentDecision accept(String text) { return new ContentDecision(true, null, text); }
        static ContentDecision reject(String reason) { return new ContentDecision(false, reason, null); }
    }
}
