package com.askrepo.indexing;

import com.askrepo.integration.AiServiceClient;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Service
public class RepositoryQuestionService {
    private static final int MAX_CONTEXT_CHARS = 12_000;
    private static final String INSUFFICIENT_ANSWER =
            "The indexed repository does not provide enough evidence to answer this question.";

    private final SemanticSearchService searchService;
    private final AiServiceClient aiServiceClient;

    public RepositoryQuestionService(SemanticSearchService searchService, AiServiceClient aiServiceClient) {
        this.searchService = searchService;
        this.aiServiceClient = aiServiceClient;
    }

    public RepositoryQuestionResponse ask(String githubUserId, long repositoryId, RepositoryQuestionRequest request) {
        RepositorySearchResponse retrieval = searchService.search(githubUserId, repositoryId,
                new RepositorySearchRequest(request.question(), request.resolvedLimit()));
        List<RepositoryAnswerSource> context = boundedSources(retrieval.results());
        if (context.isEmpty()) {
            return response(retrieval, INSUFFICIENT_ANSWER, true, List.of());
        }

        List<AiServiceClient.AskContext> aiContext = context.stream()
                .map(source -> new AiServiceClient.AskContext(source.filePath(), source.lineStart(),
                        source.lineEnd(), source.branch(), source.commitSha(), source.snippet(), source.score()))
                .toList();
        AiServiceClient.AskResult answer;
        try {
            answer = aiServiceClient.ask(githubUserId, repositoryId, retrieval.commitSha(),
                    request.question().trim(), request.resolvedLimit(), aiContext);
        } catch (RepositoryQuestionException exception) {
            throw exception;
        } catch (RuntimeException exception) {
            throw new RepositoryQuestionException(503, "LOCAL_CHAT_MODEL_UNAVAILABLE");
        }
        Map<String, RepositoryAnswerSource> sourcesByKey = new HashMap<>();
        for (RepositoryAnswerSource source : context) {
            sourcesByKey.put(identity(source.filePath(), source.lineStart(), source.lineEnd(),
                    source.commitSha(), source.snippet()), source);
        }
        List<RepositoryAnswerSource> cited = new ArrayList<>();
        for (AiServiceClient.AskSource source : answer.sources()) {
            RepositoryAnswerSource verified = sourcesByKey.get(identity(source.filePath(), source.lineStart(),
                    source.lineEnd(), source.commitSha(), source.snippet()));
            if (verified != null && !cited.contains(verified)) cited.add(verified);
        }
        String answerText = answer.answer() == null ? "" : answer.answer().trim();
        if (answer.insufficientEvidence() || answerText.isBlank() || cited.isEmpty()) {
            return response(retrieval, INSUFFICIENT_ANSWER, true, List.of());
        }
        return response(retrieval, answerText, false, cited);
    }

    private static String identity(String filePath, int lineStart, int lineEnd, String commitSha, String snippet) {
        return filePath + "\u0000" + lineStart + "\u0000" + lineEnd + "\u0000" + commitSha + "\u0000" + snippet;
    }

    private List<RepositoryAnswerSource> boundedSources(List<SearchResult> results) {
        List<RepositoryAnswerSource> sources = new ArrayList<>();
        int remaining = MAX_CONTEXT_CHARS;
        for (SearchResult result : results) {
            int size = result.snippet().length();
            if (size > remaining) continue;
            sources.add(new RepositoryAnswerSource("S" + (sources.size() + 1), result.filePath(),
                    result.lineStart(), result.lineEnd(), result.branch(), result.commitSha(),
                    result.snippet(), result.score()));
            remaining -= size;
        }
        return List.copyOf(sources);
    }

    private RepositoryQuestionResponse response(RepositorySearchResponse retrieval, String answer,
                                                boolean insufficient, List<RepositoryAnswerSource> sources) {
        return new RepositoryQuestionResponse(retrieval.repositoryId(), retrieval.repositoryFullName(),
                retrieval.branch(), retrieval.commitSha(), retrieval.question(), answer, insufficient, sources);
    }
}
