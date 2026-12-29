package com.askrepo.indexing;

import com.askrepo.integration.AiServiceClient;
import com.askrepo.repository.GitHubContentClient;
import com.askrepo.repository.GitHubRepositoryService.GitHubApiException;
import org.springframework.stereotype.Service;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

@Service
public class IndexJobProcessor {
    private static final int AI_INDEX_MAX_FILES_PER_BATCH = 50;
    private static final long AI_INDEX_MAX_BYTES_PER_BATCH = 5_000_000L;

    private final GitHubContentClient github;
    private final SourceFilePolicy filePolicy;
    private final IndexJobStore store;
    private final IndexingProperties properties;
    private final AiServiceClient aiServiceClient;

    public IndexJobProcessor(GitHubContentClient github, SourceFilePolicy filePolicy,
                             IndexJobStore store, IndexingProperties properties, AiServiceClient aiServiceClient) {
        this.github = github;
        this.filePolicy = filePolicy;
        this.store = store;
        this.properties = properties;
        this.aiServiceClient = aiServiceClient;
    }

    public void process(String jobId, String githubUserId, GitHubContentClient.RepositoryDetails repository,
                        String branch, String commitSha, String accessToken) {
        long startNanos = System.nanoTime();
        int filesSeen = 0;
        int filesIndexed = 0;
        int filesSkipped = 0;
        long indexedBytes = 0;
        try {
            store.markRunning(jobId);
            GitHubContentClient.TreeResponse response = github.getRecursiveTree(accessToken, repository, commitSha);
            List<GitHubContentClient.TreeEntry> entries = response.tree() == null ? List.of() : response.tree();
            if (response.truncated() || entries.size() > properties.maxTreeEntries()) {
                throw new IndexingException(422, "REPOSITORY_TREE_TOO_LARGE");
            }
            checkDeadline(startNanos);

            List<GitHubContentClient.TreeEntry> candidates = new ArrayList<>();
            for (GitHubContentClient.TreeEntry entry : entries) {
                if ("tree".equals(entry.type())) continue;
                filesSeen++;
                if (!"blob".equals(entry.type()) || !("100644".equals(entry.mode()) || "100755".equals(entry.mode()))) {
                    filesSkipped++;
                    continue;
                }
                SourceFilePolicy.PathDecision pathDecision = filePolicy.evaluatePath(entry.path());
                if (!pathDecision.eligible() || entry.size() == null || entry.size() < 0
                        || entry.size() > properties.maxFileBytes()) {
                    filesSkipped++;
                    continue;
                }
                candidates.add(entry);
                if (candidates.size() > properties.maxFiles()) {
                    throw new IndexingException(422, "REPOSITORY_FILE_LIMIT_EXCEEDED");
                }
            }

            List<AiServiceClient.IndexFile> acceptedFiles = new ArrayList<>();
            for (GitHubContentClient.TreeEntry entry : candidates) {
                checkDeadline(startNanos);
                byte[] bytes = github.getBlob(accessToken, repository, entry.sha());
                if (bytes.length > properties.maxFileBytes()) {
                    filesSkipped++;
                    store.updateProgress(jobId, filesSeen, filesIndexed, filesSkipped, indexedBytes);
                    continue;
                }
                SourceFilePolicy.ContentDecision content = filePolicy.evaluateContent(bytes);
                if (!content.eligible() || content.text().isBlank()) {
                    filesSkipped++;
                    store.updateProgress(jobId, filesSeen, filesIndexed, filesSkipped, indexedBytes);
                    continue;
                }
                long nextTotal = indexedBytes + bytes.length;
                if (nextTotal > properties.maxTotalBytes()) {
                    throw new IndexingException(422, "REPOSITORY_CONTENT_LIMIT_EXCEEDED");
                }
                acceptedFiles.add(new AiServiceClient.IndexFile(entry.path(), entry.sha(), content.text()));
                indexedBytes = nextTotal;
                filesIndexed++;
                store.updateProgress(jobId, filesSeen, filesIndexed, filesSkipped, indexedBytes);
            }
            checkDeadline(startNanos);
            int chunksWritten = indexInBatches(jobId, githubUserId, repository, branch, commitSha,
                    acceptedFiles, startNanos);
            store.complete(jobId, filesSeen, filesIndexed, filesSkipped, chunksWritten, indexedBytes);
        } catch (IndexingException exception) {
            store.fail(jobId, exception.code(), filesSeen, filesIndexed, filesSkipped, indexedBytes);
        } catch (GitHubApiException exception) {
            store.fail(jobId, exception.code(), filesSeen, filesIndexed, filesSkipped, indexedBytes);
        } catch (RuntimeException exception) {
            store.fail(jobId, "INDEXING_FAILED", filesSeen, filesIndexed, filesSkipped, indexedBytes);
        }
    }

    private int indexInBatches(String jobId, String githubUserId, GitHubContentClient.RepositoryDetails repository,
                               String branch, String commitSha, List<AiServiceClient.IndexFile> files,
                               long startNanos) {
        int totalChunks = 0;
        int index = 0;
        while (index < files.size()) {
            checkDeadline(startNanos);
            List<AiServiceClient.IndexFile> batch = new ArrayList<>();
            long batchBytes = 0;
            while (index < files.size() && batch.size() < AI_INDEX_MAX_FILES_PER_BATCH) {
                AiServiceClient.IndexFile file = files.get(index);
                long size = file.content().getBytes(StandardCharsets.UTF_8).length;
                if (!batch.isEmpty() && batchBytes + size > AI_INDEX_MAX_BYTES_PER_BATCH) break;
                batch.add(file);
                batchBytes += size;
                index++;
            }
            AiServiceClient.IndexResult result = aiServiceClient.indexFiles(
                    githubUserId, repository.id(), branch, commitSha, batch);
            if (result != null) totalChunks += result.chunkCount();
        }
        return totalChunks;
    }

    private void checkDeadline(long startNanos) {
        long elapsed = System.nanoTime() - startNanos;
        if (elapsed > properties.maxDurationSeconds() * 1_000_000_000L) {
            throw new IndexingException(504, "INDEXING_TIMEOUT");
        }
    }
}
