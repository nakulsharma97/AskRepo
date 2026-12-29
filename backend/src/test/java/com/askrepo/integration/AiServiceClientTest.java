package com.askrepo.integration;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.askrepo.indexing.IndexingException;
import com.askrepo.indexing.RepositoryQuestionException;
import com.askrepo.indexing.SemanticSearchException;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class AiServiceClientTest {
    private final ObjectMapper objectMapper = new ObjectMapper();
    private HttpServer server;
    private final AtomicReference<String> lastAuthorization = new AtomicReference<>();
    private final AtomicReference<String> lastBody = new AtomicReference<>();
    private final AtomicReference<String> lastUpgrade = new AtomicReference<>();
    private final AtomicReference<String> lastHttp2Settings = new AtomicReference<>();
    private volatile int status = 200;
    private volatile String responseBody = "{}";

    @BeforeEach
    void startServer() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", this::handle);
        server.start();
    }

    @AfterEach
    void stopServer() {
        server.stop(0);
    }

    private void handle(HttpExchange exchange) throws IOException {
        lastAuthorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
        lastUpgrade.set(exchange.getRequestHeaders().getFirst("Upgrade"));
        lastHttp2Settings.set(exchange.getRequestHeaders().getFirst("HTTP2-Settings"));
        lastBody.set(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
        byte[] bytes = responseBody.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
        exchange.close();
    }

    private AiServiceClient client() {
        MockEnvironment environment = new MockEnvironment()
                .withProperty("askrepo.ai-service.base-url", "http://127.0.0.1:" + server.getAddress().getPort())
                .withProperty("askrepo.ai-service.api-key", "test-token");
        return new AiServiceClient(environment, objectMapper);
    }

    @Test
    void rejectsMissingServiceApiKeyAtStartup() {
        MockEnvironment environment = new MockEnvironment()
                .withProperty("askrepo.ai-service.base-url", "http://127.0.0.1:" + server.getAddress().getPort());

        assertThatThrownBy(() -> new AiServiceClient(environment, objectMapper))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("AI_SERVICE_API_KEY");
    }

    @Test
    void sendsHttp11RequestWithoutUpgradeHeaderAndDeliversBody() throws IOException {
        responseBody = "{\"indexedModel\":\"nomic-embed-text+path-symbol-v1\",\"chunkCount\":1}";

        AiServiceClient.IndexResult result = client().indexFiles("123", 42, "main", "a".repeat(40),
                List.of(new AiServiceClient.IndexFile("src/A.java", "blob", "class A {}")));

        assertThat(result.chunkCount()).isEqualTo(1);
        assertThat(lastUpgrade.get()).isNull();
        assertThat(lastHttp2Settings.get()).isNull();
        JsonNode body = objectMapper.readTree(lastBody.get());
        assertThat(body.path("files").get(0).path("content").asText()).isEqualTo("class A {}");
    }

    @Test
    void indexSendsServiceTokenAndFiles() throws IOException {
        responseBody = "{\"indexedModel\":\"nomic-embed-text+path-symbol-v1\",\"chunkCount\":2}";
        AiServiceClient.IndexResult result = client().indexFiles("123", 42, "main", "a".repeat(40),
                List.of(new AiServiceClient.IndexFile("src/A.java", "blob", "class A {}")));

        assertThat(result.chunkCount()).isEqualTo(2);
        assertThat(lastAuthorization.get()).isEqualTo("Bearer test-token");
        JsonNode body = objectMapper.readTree(lastBody.get());
        assertThat(body.path("userId").asText()).isEqualTo("123");
        assertThat(body.path("files").get(0).path("filePath").asText()).isEqualTo("src/A.java");
    }

    @Test
    void indexMapsUpstreamFailureToSafeEmbeddingCode() {
        status = 503;
        responseBody = "{\"code\":\"EMBEDDING_SERVICE_UNAVAILABLE\",\"message\":\"secret detail\"}";

        assertThatThrownBy(() -> client().indexFiles("123", 42, "main", "a".repeat(40),
                List.of(new AiServiceClient.IndexFile("src/A.java", "blob", "class A {}"))))
                .isInstanceOf(IndexingException.class)
                .hasMessage("EMBEDDING_SERVICE_UNAVAILABLE");
    }

    @Test
    void searchParsesScopedResults() throws IOException {
        responseBody = "{\"question\":\"q\",\"results\":[{\"id\":\"askrepo-1\",\"filePath\":\"src/A.java\","
                + "\"lineStart\":1,\"lineEnd\":2,\"branch\":\"main\",\"commitSha\":\"sha\","
                + "\"snippet\":\"code\",\"score\":0.8}]}";

        AiServiceClient.SearchResult result = client().search("123", 42, "sha", "q", 8);

        assertThat(result.results()).singleElement().satisfies(hit -> {
            assertThat(hit.id()).isEqualTo("askrepo-1");
            assertThat(hit.filePath()).isEqualTo("src/A.java");
            assertThat(hit.lineEnd()).isEqualTo(2);
        });
        assertThat(lastAuthorization.get()).isEqualTo("Bearer test-token");
    }

    @Test
    void searchMapsUpstreamFailureToSafeSearchCode() {
        status = 503;
        responseBody = "{\"code\":\"SEMANTIC_SEARCH_UNAVAILABLE\",\"message\":\"raw upstream\"}";

        assertThatThrownBy(() -> client().search("123", 42, "sha", "q", 8))
                .isInstanceOf(SemanticSearchException.class)
                .hasMessage("SEMANTIC_SEARCH_UNAVAILABLE");
    }

    @Test
    void askParsesAnswerAndSources() throws IOException {
        responseBody = "{\"repositoryId\":42,\"branch\":\"main\",\"commitSha\":\"sha\",\"question\":\"q\","
                + "\"answer\":\"OAuth is configured.\",\"insufficientEvidence\":false,\"sources\":["
                + "{\"sourceId\":\"S1\",\"filePath\":\"src/A.java\",\"lineStart\":1,\"lineEnd\":2,"
                + "\"branch\":\"main\",\"commitSha\":\"sha\",\"snippet\":\"code\",\"score\":0.8}]}";

        AiServiceClient.AskResult result = client().ask("123", 42, "sha", "q", 6, List.of());

        assertThat(result.answer()).isEqualTo("OAuth is configured.");
        assertThat(result.insufficientEvidence()).isFalse();
        assertThat(result.sources()).singleElement().satisfies(source -> {
            assertThat(source.sourceId()).isEqualTo("S1");
            assertThat(source.filePath()).isEqualTo("src/A.java");
        });
    }

    @Test
    void askPreservesSafeCodesAndMapsOtherFailures() throws IOException {
        status = 503;
        responseBody = "{\"code\":\"LOCAL_CHAT_MODEL_NOT_CONFIGURED\"}";
        assertThatThrownBy(() -> client().ask("123", 42, "sha", "q", 6, List.of()))
                .isInstanceOf(RepositoryQuestionException.class)
                .hasMessage("LOCAL_CHAT_MODEL_NOT_CONFIGURED");

        responseBody = "{\"code\":\"EMBEDDING_SERVICE_UNAVAILABLE\"}";
        assertThatThrownBy(() -> client().ask("123", 42, "sha", "q", 6, List.of()))
                .isInstanceOf(RepositoryQuestionException.class)
                .hasMessage("EMBEDDING_SERVICE_UNAVAILABLE");

        responseBody = "{\"code\":\"SEMANTIC_SEARCH_UNAVAILABLE\"}";
        assertThatThrownBy(() -> client().ask("123", 42, "sha", "q", 6, List.of()))
                .isInstanceOf(RepositoryQuestionException.class)
                .hasMessage("SEMANTIC_SEARCH_UNAVAILABLE");

        status = 504;
        responseBody = "{\"code\":\"PROVIDER_TIMEOUT\",\"message\":\"raw\"}";
        assertThatThrownBy(() -> client().ask("123", 42, "sha", "q", 6, List.of()))
                .isInstanceOf(RepositoryQuestionException.class)
                .hasMessage("LOCAL_CHAT_MODEL_UNAVAILABLE");

        List<AiServiceClient.AskContext> context = List.of(new AiServiceClient.AskContext(
                "src/A.java", 1, 2, "main", "sha", "code", 0.8));
        assertThatThrownBy(() -> client().ask("123", 42, "sha", "q", 6, context))
                .isInstanceOf(RepositoryQuestionException.class);
        JsonNode body = objectMapper.readTree(lastBody.get());
        assertThat(body.path("context").get(0).path("filePath").asText()).isEqualTo("src/A.java");
        assertThat(body.path("context").get(0).path("snippet").asText()).isEqualTo("code");
    }
}
