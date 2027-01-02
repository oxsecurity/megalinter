# Environment variables of the machine given to the linters in native mode.
# No import of other MegaLinter modules here: megalinter.config uses these names

ALLOWED_ENV_NAMES = {
    "HOME",
    "USERPROFILE",
    "USER",
    "USERNAME",
    "LOGNAME",
    "TEMP",
    "TMP",
    "TMPDIR",
    "SYSTEMROOT",
    # Windows expands system folders (ProgramData...) with these: ruby's rubygems fails without them
    "SYSTEMDRIVE",
    "ALLUSERSPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "PUBLIC",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    # Set by native mode on Windows: commands are not searched in the current folder
    "NODEFAULTCURRENTDIRECTORYINEXEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "COMMONPROGRAMFILES",
    "OS",
    "PROCESSOR_ARCHITECTURE",
    "NUMBER_OF_PROCESSORS",
    "LANG",
    "LANGUAGE",
    "TERM",
    "TZ",
    "SHELL",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
    "GIT_SSL_CAINFO",
    # Trust settings of the package managers behind proxies inspecting HTTPS (not secrets)
    "UV_NATIVE_TLS",
    "UV_SYSTEM_CERTS",
    "PIP_CERT",
    "NPM_CONFIG_CAFILE",
    "NODE_USE_SYSTEM_CA",
    "FORCE_COLOR",
    "NO_COLOR",
    "CI",
    # Python installed by uv for the engine: the Python linters use it too
    "UV_PYTHON_INSTALL_DIR",
    "UV_PYTHON_PREFERENCE",
    # Toolchain locations (not secrets): linters launched by a runtime need them
    "JAVA_HOME",
    "DOTNET_ROOT",
    "DOTNET_ROOT_X64",
    "DOTNET_CLI_HOME",
    "NUGET_PACKAGES",
    "GOROOT",
    "GOPATH",
    "GOMODCACHE",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    "GEM_HOME",
    "GEM_PATH",
    "R_HOME",
    "R_LIBS_USER",
    "PERL5LIB",
    "PERL_LOCAL_LIB_ROOT",
    "COMPOSER_HOME",
    "PSMODULEPATH",
}
MACHINE_ENV_PREFIXES = ("LC_", "XDG_")
ALLOWED_ENV_PREFIXES = MACHINE_ENV_PREFIXES + ("MEGALINTER_", "MEGALINTER")
PATH_NAME = "PATH"

# Variables making a program load code or options chosen by their value. Native mode does not
# give them to the linters by default, but the server gives every variable of the configuration
CODE_LOADING_ENV_NAMES = {
    "BASH_ENV",
    "CLASSPATH",
    "DOTNET_STARTUP_HOOKS",
    "GIT_ASKPASS",
    "GIT_EXEC_PATH",
    "GIT_EXTERNAL_DIFF",
    "GIT_SSH",
    "GIT_SSH_COMMAND",
    "JAVA_TOOL_OPTIONS",
    "JDK_JAVA_OPTIONS",
    "_JAVA_OPTIONS",
    "LUA_INIT",
    "NODE_OPTIONS",
    "NODE_PATH",
    "PERL5DB",
    "PERL5OPT",
    "PHPRC",
    "PHP_INI_SCAN_DIR",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONSTARTUP",
    "PYTHONUSERBASE",
    "RUBYLIB",
    "RUBYOPT",
    "R_ENVIRON",
    "R_ENVIRON_USER",
    "R_LIBS",
    "R_PROFILE",
    "R_PROFILE_USER",
    "RUSTC",
}
CODE_LOADING_ENV_PREFIXES = ("BASH_FUNC_", "DYLD_", "GIT_CONFIG", "LD_")
# JAVA_OPTS, PMD_JAVA_OPTS, DETEKT_CLI_OPTS...: added to the java command by the start scripts
CODE_LOADING_ENV_SUFFIXES = ("JAVA_OPTS", "_CLI_OPTS", "RUSTC_WRAPPER", "_RUSTC")


# Variables of the machine that an analyzed repository must not define: they choose the
# programs and libraries that are run (PATH, LD_PRELOAD, JAVA_HOME...) or where the downloads
# come from (proxies, certificates). Any case: "Path" is PATH on Windows
def is_machine_env_name(name):
    upper = name.upper()
    return (
        upper == PATH_NAME
        or upper in ALLOWED_ENV_NAMES
        or upper in CODE_LOADING_ENV_NAMES
        or upper.startswith(MACHINE_ENV_PREFIXES + CODE_LOADING_ENV_PREFIXES)
        or upper.endswith(CODE_LOADING_ENV_SUFFIXES)
    )
