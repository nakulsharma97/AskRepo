package com.repomind.integration;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.repomind.indexing.IndexingException;
import com.repomind.indexing.RepositoryQuestionException;
import com.repomind.indexing.SemanticSearchException;
import org.springframework.core.env.Environment;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Internal HTTP client for ai-service. Ownership and user identity stay in Spring. */
@Component
public class AiServiceClient {
    private final RestClient client;
    private final RestClient searchClient;
    private final ObjectMapper objectMapper;

    public AiServiceClient(Environment environment, ObjectMapper objectMapper) {
        String baseUrl = environment.getProperty("repomind.ai-service.base-url", "http://localhost:8001");
        String apiKey = environment.getProperty("repomind.ai-service.api-key", "");
        long connectTimeout = environment.getProperty(
                "repomind.ai-service.connect-timeout-seconds", Long.class, 3L);
        long readTimeout = environment.getProperty("repomind.ai-service.timeout-seconds", Long.class, 120L);
        long searchTimeout = environment.getProperty(
                "repomind.ai-service.search-timeout-seconds", Long.class, 30L);
        this.objectMapper = objectMapper;
        this.client = buildClient(baseUrl, apiKey, connectTimeout, readTimeout);
        this.searchClient = buildClient(baseUrl, apiKey, connectTimeout, searchTimeout);
    }

    AiServiceClient(RestClient client, RestClient searchClient, ObjectMapper objectMapper) {
        this.client = client;
        this.searchClient = searchClient;
        this.objectMapper = objectMapper;
    }

    private static RestClient buildClient(String baseUrl, String apiKey, long connectSeconds, long readSeconds) {
        HttpClient httpClient = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(Math.max(1, connectSeconds)))
                .build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(httpClient);
        factory.setReadTimeout(Duration.ofSeconds(Math.max(1, readSeconds)));
        RestClient.Builder builder = RestClient.builder()
                .baseUrl(baseUrl)
                .requestFactory(factory);
        if (!apiKey.isBlank()) {
            builder.defaultHeader("Authorization", "Bearer " + apiKey);
        }
        return builder.build();
    }

    public record IndexFile(String filePath, String blobSha, String content) { }

    public record IndexResult(int chunkCount) { }

    public record SearchHit(String id, String filePath, int lineStart, int lineEnd, String branch,
                            String commitSha, String snippet, double score) { }

    public record SearchResult(List<SearchHit> results) { }

    public record AskSource(String sourceId, String filePath, int lineStart, int lineEnd, String branch,
                            String commitSha, String snippet, double score) { }

    public record AskResult(String answer, boolean insufficientEvidence, List<AskSource> sources) { }

    public IndexResult indexFiles(String userId, long repositoryId, String branch, String commitSha,
                                  List<IndexFile> files) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("userId", userId);
        body.put("repositoryId", repositoryId);
        body.put("branch", branch);
        body.put("commitSha", commitSha);
        body.put("files", files);
        try {
            JsonNode response = client.post().uri("/index").body(body).retrieve().body(JsonNode.class);
            int chunkCount = response == null ? 0 : response.path("chunkCount").asInt(0);
            return new IndexResult(chunkCount);
        } catch (RestClientResponseException exception) {
            if (exception.getStatusCode().value() == 400 || exception.getStatusCode().value() == 413) {
                throw new IndexingException(422, "INDEXING_FAILED");
            }
            throw new IndexingException(503, "EMBEDDING_SERVICE_UNAVAILABLE");
        } catch (RestClientException exception) {
            throw new IndexingException(503, "EMBEDDING_SERVICE_UNAVAILABLE");
        }
    }

    public SearchResult search(String userId, long repositoryId, String commitSha, String question, int limit) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("userId", userId);
        body.put("repositoryId", repositoryId);
        body.put("commitSha", commitSha);
        body.put("question", question);
        body.put("limit", limit);
        try {
            JsonNode response = searchClient.post().uri("/search").body(body).retrieve().body(JsonNode.class);
            List<SearchHit> hits = new ArrayList<>();
            if (response != null) {
                for (JsonNode item : response.path("results")) {
                    hits.add(new SearchHit(
                            item.path("id").asText(""),
                            item.path("filePath").asText(""),
                            item.path("lineStart").asInt(0),
                            item.path("lineEnd").asInt(0),
                            item.path("branch").asText(""),
                            item.path("commitSha").asText(""),
                            item.path("snippet").asText(""),
                            item.path("score").asDouble(0)));
                }
            }
            return new SearchResult(List.copyOf(hits));
        } catch (RestClientResponseException exception) {
            String code = upstreamCode(exception, "SEMANTIC_SEARCH_UNAVAILABLE");
            if (!"EMBEDDING_SERVICE_UNAVAILABLE".equals(code)) code = "SEMANTIC_SEARCH_UNAVAILABLE";
            throw new SemanticSearchException(503, code);
        } catch (RestClientException exception) {
            throw new SemanticSearchException(503, "SEMANTIC_SEARCH_UNAVAILABLE");
        }
    }

    public AskResult ask(String userId, long repositoryId, String commitSha, String question, int limit) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("userId", userId);
        body.put("repositoryId", repositoryId);
        body.put("commitSha", commitSha);
        body.put("question", question);
        body.put("limit", limit);
        try {
            JsonNode response = client.post().uri("/ask").body(body).retrieve().body(JsonNode.class);
            List<AskSource> sources = new ArrayList<>();
            if (response != null) {
                for (JsonNode item : response.path("sources")) {
                    sources.add(new AskSource(
                            item.path("sourceId").asText(""),
                            item.path("filePath").asText(""),
                            item.path("lineStart").asInt(0),
                            item.path("lineEnd").asInt(0),
                            item.path("branch").asText(""),
                            item.path("commitSha").asText(""),
                            item.path("snippet").asText(""),
                            item.path("score").asDouble(0)));
                }
            }
            return new AskResult(
                    response == null ? "" : response.path("answer").asText(""),
                    response != null && response.path("insufficientEvidence").asBoolean(false),
                    List.copyOf(sources));
        } catch (RestClientResponseException exception) {
            String code = upstreamCode(exception, "LOCAL_CHAT_MODEL_UNAVAILABLE");
            if (!"LOCAL_CHAT_MODEL_NOT_CONFIGURED".equals(code)) code = "LOCAL_CHAT_MODEL_UNAVAILABLE";
            throw new RepositoryQuestionException(503, code);
        } catch (RestClientException exception) {
            throw new RepositoryQuestionException(503, "LOCAL_CHAT_MODEL_UNAVAILABLE");
        }
    }

    private String upstreamCode(RestClientResponseException exception, String fallback) {
        try {
            JsonNode node = objectMapper.readTree(exception.getResponseBodyAsString());
            String code = node == null ? "" : node.path("code").asText("");
            return code.isBlank() ? fallback : code;
        } catch (Exception ignored) {
            return fallback;
        }
    }
}
