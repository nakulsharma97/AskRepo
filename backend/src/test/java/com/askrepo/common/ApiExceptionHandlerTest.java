package com.askrepo.common;

import com.askrepo.indexing.IndexingException;
import com.askrepo.repository.GitHubRepositoryService.GitHubApiException;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

class ApiExceptionHandlerTest {
    private final ApiExceptionHandler handler = new ApiExceptionHandler();

    @Test
    void unknownCodesUseAGeneralErrorMessage() {
        var response = handler.handleIndexing(new IndexingException(500, "UNRECOGNIZED_ERROR"));

        assertThat(response.getBody()).containsEntry("code", "UNRECOGNIZED_ERROR")
                .containsEntry("message", "The request could not be completed. Try again later.");
    }

    @Test
    void githubErrorsHaveSpecificMessages() {
        var unavailable = handler.handleGitHubApi(new GitHubApiException(503, "GITHUB_UNAVAILABLE", null));
        var notFound = handler.handleGitHubApi(new GitHubApiException(404, "GITHUB_RESOURCE_NOT_FOUND", null));

        assertThat(unavailable.getBody().get("message"))
                .isEqualTo("GitHub is unavailable or returned an error. Try again later.");
        assertThat(notFound.getBody().get("message"))
                .isEqualTo("GitHub could not find this repository, branch, or file. Check that it is public and try again.");
    }
}
