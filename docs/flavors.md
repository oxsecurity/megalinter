---
title: MegaLinter Flavors for better performances
description: Use one of the numerous MegaLinter flavors to run MegaLinter even faster with only the linters you need
---
<!-- markdownlint-disable MD013 -->

# Flavors

To improve run performance, we provide **flavored MegaLinter images** containing only the linters related to a project type.

- When using the default MegaLinter, if a MegaLinter flavor would cover all your project requirements, a message is added in the logs.
- If your project uses a MegaLinter flavor that doesn't cover linter requirements, an error message will be thrown with instructions on how to solve the issue.

<!-- flavors-table-start -->
|                                                                         <!-- -->                                                                         | Flavor                                                 | Description                                                            | Embedded linters |
|:--------------------------------------------------------------------------------------------------------------------------------------------------------:|:-------------------------------------------------------|:-----------------------------------------------------------------------|:----------------:|
| <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/images/mega-linter-square.png" alt="" height="32px" class="megalinter-icon"></a> | [all](https://megalinter.io/11.0.1/supported-linters/) | Default MegaLinter Flavor                                              |       129        |
|        <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/c_cpp.ico" alt="" height="32px" class="megalinter-icon"></a>        | [c_cpp](flavors/c_cpp.md)                              | Optimized for pure C/C++ projects                                      |        58        |
|      <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/ci_light.ico" alt="" height="32px" class="megalinter-icon"></a>       | [ci_light](flavors/ci_light.md)                        | Optimized for CI items (Dockerfile, Jenkinsfile, JSON/YAML schemas,XML |        23        |
|       <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/cupcake.ico" alt="" height="32px" class="megalinter-icon"></a>       | [cupcake](flavors/cupcake.md)                          | MegaLinter for the most commonly used languages                        |        97        |
|    <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/documentation.ico" alt="" height="32px" class="megalinter-icon"></a>    | [documentation](flavors/documentation.md)              | MegaLinter for documentation projects                                  |        52        |
|       <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/dotnet.ico" alt="" height="32px" class="megalinter-icon"></a>        | [dotnet](flavors/dotnet.md)                            | Optimized for C, C++, C# or VB based projects                          |        65        |
|      <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/dotnetweb.ico" alt="" height="32px" class="megalinter-icon"></a>      | [dotnetweb](flavors/dotnetweb.md)                      | Optimized for C, C++, C# or VB based projects with JS/TS               |        79        |
|     <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/formatters.ico" alt="" height="32px" class="megalinter-icon"></a>      | [formatters](flavors/formatters.md)                    | Contains only formatters                                               |        20        |
|         <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/go.ico" alt="" height="32px" class="megalinter-icon"></a>          | [go](flavors/go.md)                                    | Optimized for GO based projects                                        |        54        |
|        <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/java.ico" alt="" height="32px" class="megalinter-icon"></a>         | [java](flavors/java.md)                                | Optimized for JAVA based projects                                      |        55        |
|     <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/javascript.ico" alt="" height="32px" class="megalinter-icon"></a>      | [javascript](flavors/javascript.md)                    | Optimized for JAVASCRIPT or TYPESCRIPT based projects                  |        67        |
|         <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/php.ico" alt="" height="32px" class="megalinter-icon"></a>         | [php](flavors/php.md)                                  | Optimized for PHP based projects                                       |        57        |
|       <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/python.ico" alt="" height="32px" class="megalinter-icon"></a>        | [python](flavors/python.md)                            | Optimized for PYTHON based projects                                    |        69        |
|        <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/ruby.ico" alt="" height="32px" class="megalinter-icon"></a>         | [ruby](flavors/ruby.md)                                | Optimized for RUBY based projects                                      |        53        |
|        <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/rust.ico" alt="" height="32px" class="megalinter-icon"></a>         | [rust](flavors/rust.md)                                | Optimized for RUST based projects                                      |        53        |
|     <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/salesforce.ico" alt="" height="32px" class="megalinter-icon"></a>      | [salesforce](flavors/salesforce.md)                    | Optimized for Salesforce based projects                                |        58        |
|      <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/security.ico" alt="" height="32px" class="megalinter-icon"></a>       | [security](flavors/security.md)                        | Optimized for security                                                 |        23        |
|        <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/swift.ico" alt="" height="32px" class="megalinter-icon"></a>        | [swift](flavors/swift.md)                              | Optimized for SWIFT based projects                                     |        53        |
|      <img src="https://github.com/oxsecurity/megalinter/raw/main/docs/assets/icons/terraform.ico" alt="" height="32px" class="megalinter-icon"></a>      | [terraform](flavors/terraform.md)                      | Optimized for TERRAFORM based projects                                 |        57        |
<!-- flavors-table-end -->

If you need a new flavor, [post an issue](https://github.com/oxsecurity/megalinter/issues) :wink:

You can also generate your own [custom flavors](https://megalinter.io/beta/custom-flavors/) to include exactly the linters you need in your MegaLinter Docker image.


