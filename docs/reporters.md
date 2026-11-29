---
title: MegaLinter Reporters Guide
description: "List of all available reporters: Text, SARIF, TAP, GitHub, Gitlab, Azure, IDE, File.io, Email, JSON…"
---
<!-- markdownlint-disable MD013 -->

# Reporters

MegaLinter can generate various reports that you can activate or deactivate and customize.

|                                                                            | Reporter                                                                   | Description                                                                                                   | Default                      |
|----------------------------------------------------------------------------|----------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|------------------------------|
| :material-file-document-outline:{ .ml-reporter-icon }                      | [Text files](reporters/TextReporter.md)                                    | Generates **One log file by linter** + suggestions for fixes that can not be automated                        | Active                       |
| ![SARIF](assets/icons/integrations/sarif.png){ .ml-reporter-icon }         | [SARIF (beta)](reporters/SarifReporter.md)                                 | Generates an aggregated SARIF output file                                                                     | Inactive                     |
| ![GitHub](assets/icons/integrations/github.png){ .ml-reporter-icon }       | [GitHub Pull Request comments](reporters/GitHubCommentReporter.md)         | MegaLinter posts a comment on the PR with a summary of lint results, and links to detailed logs               | Active if GitHub Action      |
| ![GitLab](assets/icons/integrations/gitlab.png){ .ml-reporter-icon }       | [Gitlab Merge Request comments](reporters/GitlabCommentReporter.md)        | Mega-Linter posts a comment on the MR with a summary of lint results, and links to detailed logs              | Active if in Gitlab CI       |
| ![Azure](assets/icons/integrations/azure.png){ .ml-reporter-icon }         | [Azure Pipelines Pull Request comments](reporters/AzureCommentReporter.md) | Mega-Linter posts a comment on the PR with a summary of lint results, and links to detailed logs              | Active if in Azure Pipelines |
| ![Bitbucket](assets/icons/integrations/bitbucket.png){ .ml-reporter-icon } | [Bitbucket Pull Request comments](reporters/BitbucketCommentReporter.md)   | Mega-Linter posts a comment on the PR with a summary of lint results, and links to detailed logs              | Active if in Bitbucket CI    |
| ![Grafana](assets/icons/integrations/grafana.png){ .ml-reporter-icon }     | [API (Grafana)](reporters/ApiReporter.md)                                  | Sends logs and metrics to Grafana endpoint (Loki / Prometheus)                                                | Inactive                     |
| :material-folder-zip-outline:{ .ml-reporter-icon }                         | [Updated sources](reporters/UpdatedSourcesReporter.md)                     | Zip containing **all formatted and autofixed sources** so you can extract them in your repository             | Active                       |
| :material-microsoft-visual-studio-code:{ .ml-reporter-icon }               | [IDE Configuration](reporters/ConfigReporter.md)                           | Apply MegaLinter configuration in your local IDE with linter config files and IDE extensions                  | Active                       |
| ![GitHub](assets/icons/integrations/github.png){ .ml-reporter-icon }       | [GitHub Status](reporters/GitHubStatusReporter.md)                         | One GitHub status by linter on the PR, with links to detailed logs                                            | Active if GitHub Action      |
| :material-cloud-upload-outline:{ .ml-reporter-icon }                       | [File.io](reporters/FileIoReporter.md)                                     | **Send reports on file.io** so you can access them with a simple hyperlink provided at the end of console log | Inactive                     |
| :material-code-json:{ .ml-reporter-icon }                                  | [JSON](reporters/JsonReporter.md)                                          | Generates a JSON output report file                                                                           | Inactive                     |
| :material-email-outline:{ .ml-reporter-icon }                              | [Email](reporters/EmailReporter.md)                                        | Receive **all reports on your e-mail**, if you can not use artifacts                                          | Active                       |
| :material-test-tube:{ .ml-reporter-icon }                                  | [TAP files](reporters/TapReporter.md)                                      | One file by linter following [**Test Anything Protocol**](https://testanything.org/) format                   | Active                       |
| :material-console:{ .ml-reporter-icon }                                    | [Console](reporters/ConsoleReporter.md)                                    | **Execution logs** visible in **console** with **summary table** and **links to other reports** at the end    | Active                       |
| :material-language-markdown-outline:{ .ml-reporter-icon }                  | [Markdown Summary](reporters/MarkdownSummaryReporter.md)                   | Generates a Markdown summary report file                                                                      | Inactive                     |

