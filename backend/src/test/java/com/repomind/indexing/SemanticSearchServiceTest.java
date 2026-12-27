package com.repomind.indexing;

import com.repomind.integration.AiServiceClient;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class SemanticSearchServiceTest {
    @Mock private IndexJobRepository jobs;
    @Mock private AiServiceClient aiServiceClient;

    private SemanticSearchService service;
    private IndexJobEntity job;

    @BeforeEach
    void setUp() {
        service = new SemanticSearchService(jobs, aiServiceClient);
        job = new IndexJobEntity("job-1", "12345", 42, "owner/repo", "main", "commit-sha");
        job.succeed(1, 1, 0, 1, 80);
    }

    @Test
    void routesSearchThroughAiServiceAndReturnsOwnedSnapshotMetadata() {
        when(jobs.findFirstByGithubRepositoryIdAndGithubUserIdAndStatusOrderByFinishedAtDesc(
                42, "12345", IndexJobStatus.SUCCEEDED)).thenReturn(Optional.of(job));
        when(aiServiceClient.search("12345", 42, "commit-sha", "where is auth?", 5)).thenReturn(
                new AiServiceClient.SearchResult(List.of(
                        new AiServiceClient.SearchHit("repomind-1", "src/Auth.java", 4, 4,
                                "main", "commit-sha", "public void authenticate() {}", 2.0),
                        new AiServiceClient.SearchHit("repomind-2", "src/Old.java", 1, 2,
                                "main", "other-commit", "old code", 0.99))));

        RepositorySearchResponse response = service.search("12345", 42,
                new RepositorySearchRequest("where is auth?", 5));

        assertThat(response.repositoryFullName()).isEqualTo("owner/repo");
        assertThat(response.branch()).isEqualTo("main");
        assertThat(response.commitSha()).isEqualTo("commit-sha");
        assertThat(response.results()).singleElement().satisfies(result -> {
            assertThat(result.filePath()).isEqualTo("src/Auth.java");
            assertThat(result.lineStart()).isEqualTo(4);
            assertThat(result.commitSha()).isEqualTo("commit-sha");
            assertThat(result.snippet()).isEqualTo("public void authenticate() {}");
            assertThat(result.score()).isEqualTo(1.0);
        });
    }

    @Test
    void returnsIndexRequiredWhenNoOwnedCompletedSnapshotExists() {
        when(jobs.findFirstByGithubRepositoryIdAndGithubUserIdAndStatusOrderByFinishedAtDesc(
                42, "12345", IndexJobStatus.SUCCEEDED)).thenReturn(Optional.empty());

        assertThatThrownBy(() -> service.search("12345", 42,
                new RepositorySearchRequest("question", null)))
                .isInstanceOf(SemanticSearchException.class)
                .hasMessage("REPOSITORY_NOT_INDEXED");
        verify(aiServiceClient, never()).search(anyString(), anyLong(), anyString(), anyString(), anyInt());
    }

    @Test
    void returnsEmptyResultsWhenAiServiceHasNoMatches() {
        when(jobs.findFirstByGithubRepositoryIdAndGithubUserIdAndStatusOrderByFinishedAtDesc(
                42, "12345", IndexJobStatus.SUCCEEDED)).thenReturn(Optional.of(job));
        when(aiServiceClient.search("12345", 42, "commit-sha", "unmatched question", 8))
                .thenReturn(new AiServiceClient.SearchResult(List.of()));

        assertThat(service.search("12345", 42,
                new RepositorySearchRequest("unmatched question", null)).results()).isEmpty();
    }

    @Test
    void mapsAiServiceFailuresToSafeSemanticSearchCode() {
        when(jobs.findFirstByGithubRepositoryIdAndGithubUserIdAndStatusOrderByFinishedAtDesc(
                42, "12345", IndexJobStatus.SUCCEEDED)).thenReturn(Optional.of(job));
        when(aiServiceClient.search("12345", 42, "commit-sha", "question", 8))
                .thenThrow(new SemanticSearchException(503, "SEMANTIC_SEARCH_UNAVAILABLE"));

        assertThatThrownBy(() -> service.search("12345", 42,
                new RepositorySearchRequest("question", null)))
                .isInstanceOf(SemanticSearchException.class)
                .hasMessage("SEMANTIC_SEARCH_UNAVAILABLE");
    }
}
