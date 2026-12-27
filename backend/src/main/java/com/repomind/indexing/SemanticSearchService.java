package com.repomind.indexing;

import com.repomind.integration.AiServiceClient;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;

@Service
public class SemanticSearchService {
    private final IndexJobRepository jobs;
    private final AiServiceClient aiServiceClient;

    public SemanticSearchService(IndexJobRepository jobs, AiServiceClient aiServiceClient) {
        this.jobs = jobs;
        this.aiServiceClient = aiServiceClient;
    }

    public RepositorySearchResponse search(String githubUserId, long repositoryId,
                                           RepositorySearchRequest request) {
        if (githubUserId == null || !githubUserId.matches("\\d+")) {
            throw new SemanticSearchException(401, "AUTHENTICATION_REQUIRED");
        }
        IndexJobEntity job = jobs.findFirstByGithubRepositoryIdAndGithubUserIdAndStatusOrderByFinishedAtDesc(
                        repositoryId, githubUserId, IndexJobStatus.SUCCEEDED)
                .orElseThrow(() -> new SemanticSearchException(404, "REPOSITORY_NOT_INDEXED"));
        String question = request.question().trim();
        AiServiceClient.SearchResult response;
        try {
            response = aiServiceClient.search(githubUserId, repositoryId, job.getCommitSha(),
                    question, request.resolvedLimit());
        } catch (SemanticSearchException exception) {
            throw exception;
        } catch (RuntimeException exception) {
            throw new SemanticSearchException(503, "SEMANTIC_SEARCH_UNAVAILABLE");
        }
        List<SearchResult> results = new ArrayList<>();
        for (AiServiceClient.SearchHit hit : response.results()) {
            if (results.size() >= request.resolvedLimit()) break;
            if (!job.getCommitSha().equals(hit.commitSha())) continue;
            if (hit.filePath() == null || hit.filePath().isBlank()) continue;
            if (hit.lineStart() < 1 || hit.lineEnd() < hit.lineStart()) continue;
            results.add(new SearchResult(hit.filePath(), hit.lineStart(), hit.lineEnd(),
                    job.getBranchName(), job.getCommitSha(), hit.snippet() == null ? "" : hit.snippet(),
                    clampScore(hit.score())));
        }
        return new RepositorySearchResponse(repositoryId, job.getRepositoryFullName(), job.getBranchName(),
                job.getCommitSha(), question, List.copyOf(results));
    }

    private static double clampScore(double score) {
        return Math.max(0d, Math.min(1d, score));
    }
}
