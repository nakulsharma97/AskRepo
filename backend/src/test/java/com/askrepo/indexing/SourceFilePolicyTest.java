package com.askrepo.indexing;

import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;

import static org.assertj.core.api.Assertions.assertThat;

class SourceFilePolicyTest {
    private final SourceFilePolicy policy = new SourceFilePolicy();

    @Test
    void excludesGeneratedSensitiveAndBinaryPaths() {
        assertThat(policy.evaluatePath("src/main/App.java").eligible()).isTrue();
        assertThat(policy.evaluatePath("node_modules/pkg/index.js").eligible()).isFalse();
        assertThat(policy.evaluatePath(".env.local").eligible()).isFalse();
        assertThat(policy.evaluatePath("assets/logo.png").eligible()).isFalse();
        assertThat(policy.evaluatePath("../outside.java").eligible()).isFalse();
    }

    @Test
    void rejectsBinaryAndLikelySecretContents() {
        assertThat(policy.evaluateContent(new byte[]{'a', 0, 'b'}).eligible()).isFalse();
        String secret = "api_secret='" + "made-up-long-demo-value" + "'";
        assertThat(policy.evaluateContent(secret.getBytes(StandardCharsets.UTF_8)).reason()).isEqualTo("LIKELY_SECRET");
        assertThat(policy.evaluateContent("class Example {}".getBytes(StandardCharsets.UTF_8)).text())
                .isEqualTo("class Example {}");
    }

    @Test
    void rejectsSecretsInCodeDeclarationsEnvPrefixedNamesAndJsonOrYamlKeys() {
        for (String content : new String[]{
                "String password = \"s3cr3tP4ssw0rdValue\";",
                "private static final String DB_PASSWORD = \"realProductionValue123\";",
                "const apiKey = `abc123xyz789`;",
                "DB_PASSWORD=realProductionValue123",
                "export MYSQL_ROOT_PASSWORD=realProductionValue123",
                "{\"database\": {\"password\": \"hunter2secretvalue\"}}",
                "db_password: realProductionValue123",
                "spring.datasource.password=realProductionValue123"}) {
            assertThat(policy.evaluateContent(content.getBytes(StandardCharsets.UTF_8)).reason())
                    .as(content).isEqualTo("LIKELY_SECRET");
        }
    }

    @Test
    void acceptsHarmlessSecretPlaceholders() {
        for (String content : new String[]{
                "String password = \"\";",
                "String password = \"changeme\";",
                "DB_PASSWORD=replace-with-a-local-secret",
                "DB_PASSWORD=${DB_PASSWORD}",
                "password: \"your-password-here\"",
                "password: changeme",
                "{\"password\": \"<your password>\"}",
                "String token = \"example-token-value\";"}) {
            assertThat(policy.evaluateContent(content.getBytes(StandardCharsets.UTF_8)).eligible())
                    .as(content).isTrue();
        }
    }

    @Test
    void acceptsCredentialOptionsAndSecretPropertyReferences() {
        String content = String.join("\n",
                "credentials: 'same-origin',",
                "token: response.accessToken,",
                "password: form.password");

        assertThat(policy.evaluateContent(content.getBytes(StandardCharsets.UTF_8)).eligible()).isTrue();
    }

    @Test
    void continuesToRejectSecretAssignmentsAndKnownCredentialFormats() {
        for (String content : new String[]{
                "db.password=Zx9qLm2pQr7t",
                "password: \"Zx9qLm2pQr7t\"",
                "token: abcdefgh.ijklmnop",
                "token: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature",
                "ghp_abcdefghijklmnopqrstuvwxyz123456",
                "AKIA1234567890ABCDEF",
                "-----BEGIN PRIVATE KEY-----"}) {
            assertThat(policy.evaluateContent(content.getBytes(StandardCharsets.UTF_8)).reason())
                    .as(content).isEqualTo("LIKELY_SECRET");
        }
    }
}
