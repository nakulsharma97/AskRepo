package com.askrepo.indexing;

import com.askrepo.integration.AiServiceClient;
import com.askrepo.repository.GitHubContentClient;
import org.junit.jupiter.api.Test;
import org.mockito.InOrder;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class IndexJobProcessorTest {
    @Mock private GitHubContentClient github;
    @Mock private IndexJobStore store;
    @Mock private AiServiceClient aiServiceClient;

    private IndexingProperties properties(int maxFiles) {
        return new IndexingProperties(maxFiles, 1024, 4096, 1000, 5, 2, 600,
                new IndexingProperties.Executor(1, 2, 4));
    }

    @Test
    void failsTruncatedTreeInsteadOfCallingAiService() {
        var repository = new GitHubContentClient.RepositoryDetails(42, "octocat/Hello-World", "public", "main");
        when(github.getRecursiveTree("token", repository, "commit-sha"))
                .thenReturn(new GitHubContentClient.TreeResponse(true, List.of()));
        IndexJobProcessor processor = new IndexJobProcessor(github, new SourceFilePolicy(),
                store, properties(50), aiServiceClient);

        processor.process("job-1", "github-user-1", repository, "main", "commit-sha", "token");

        verify(store).fail("job-1", "REPOSITORY_TREE_TOO_LARGE", 0, 0, 0, 0);
        verify(aiServiceClient, never()).indexFiles(anyString(), anyLong(), anyString(), anyString(), anyList());
        verify(store, never()).complete(anyString(), anyInt(), anyInt(), anyInt(), anyInt(), anyLong());
    }

    @Test
    void indexesThroughAiServiceBeforeMarkingJobSuccessful() {
        var repository = new GitHubContentClient.RepositoryDetails(42, "octocat/Hello-World", "public", "main");
        when(github.getRecursiveTree("token", repository, "commit-sha")).thenReturn(new GitHubContentClient.TreeResponse(
                false, List.of(new GitHubContentClient.TreeEntry("src/App.java", "100644", "blob", "blob-sha", 16L))));
        when(github.getBlob("token", repository, "blob-sha"))
                .thenReturn("class App {}\n".getBytes(StandardCharsets.UTF_8));
        when(aiServiceClient.indexFiles(anyString(), anyLong(), anyString(), anyString(), anyList()))
                .thenReturn(new AiServiceClient.IndexResult(1));
        IndexJobProcessor processor = new IndexJobProcessor(github, new SourceFilePolicy(),
                store, properties(50), aiServiceClient);

        processor.process("job-1", "github-user-1", repository, "main", "commit-sha", "token");

        InOrder order = org.mockito.Mockito.inOrder(aiServiceClient, store);
        order.verify(aiServiceClient).indexFiles(eq("github-user-1"), eq(42L), eq("main"),
                eq("commit-sha"), anyList());
        order.verify(store).complete(eq("job-1"), eq(1), eq(1), eq(0), eq(1), anyLong());
        verify(store, never()).fail(anyString(), anyString(), anyInt(), anyInt(), anyInt(), anyLong());
    }

    @Test
    void doesNotMarkJobSuccessfulWhenAnyAiServiceBatchFails() {
        var repository = new GitHubContentClient.RepositoryDetails(42, "octocat/Hello-World", "public", "main");
        when(github.getRecursiveTree("token", repository, "commit-sha")).thenReturn(new GitHubContentClient.TreeResponse(
                false, List.of(new GitHubContentClient.TreeEntry("src/App.java", "100644", "blob", "blob-sha", 16L))));
        when(github.getBlob("token", repository, "blob-sha"))
                .thenReturn("class App {}\n".getBytes(StandardCharsets.UTF_8));
        org.mockito.Mockito.doThrow(new IndexingException(503, "EMBEDDING_SERVICE_UNAVAILABLE"))
                .when(aiServiceClient).indexFiles(anyString(), anyLong(), anyString(), anyString(), anyList());
        IndexJobProcessor processor = new IndexJobProcessor(github, new SourceFilePolicy(),
                store, properties(50), aiServiceClient);

        processor.process("job-1", "github-user-1", repository, "main", "commit-sha", "token");

        verify(store).fail("job-1", "EMBEDDING_SERVICE_UNAVAILABLE", 1, 1, 0, 13);
        verify(store, never()).complete(anyString(), anyInt(), anyInt(), anyInt(), anyInt(), anyLong());
    }

    @Test
    void indexesAllBatchesBeforeCompletingJob() {
        var repository = new GitHubContentClient.RepositoryDetails(42, "octocat/Hello-World", "public", "main");
        List<GitHubContentClient.TreeEntry> entries = new ArrayList<>();
        for (int i = 0; i < 51; i++) {
            entries.add(new GitHubContentClient.TreeEntry("src/File" + i + ".java", "100644", "blob",
                    "blob-" + i, 16L));
            when(github.getBlob("token", repository, "blob-" + i))
                    .thenReturn(("class File" + i + " {}\n").getBytes(StandardCharsets.UTF_8));
        }
        when(github.getRecursiveTree("token", repository, "commit-sha"))
                .thenReturn(new GitHubContentClient.TreeResponse(false, entries));
        when(aiServiceClient.indexFiles(anyString(), anyLong(), anyString(), anyString(), anyList()))
                .thenReturn(new AiServiceClient.IndexResult(1));
        IndexJobProcessor processor = new IndexJobProcessor(github, new SourceFilePolicy(),
                store, properties(100), aiServiceClient);

        processor.process("job-1", "github-user-1", repository, "main", "commit-sha", "token");

        verify(aiServiceClient, org.mockito.Mockito.times(2))
                .indexFiles(anyString(), anyLong(), anyString(), anyString(), anyList());
        verify(store).complete(eq("job-1"), eq(51), eq(51), eq(0), eq(2), anyLong());
    }
}
