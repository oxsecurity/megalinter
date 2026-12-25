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


# Variables of the machine that an analyzed repository must not define: they choose the
# programs and libraries that are run (PATH, PERL5LIB, JAVA_HOME...) or where the downloads
# come from (proxies, certificates). Any case: "Path" is PATH on Windows
def is_machine_env_name(name):
    upper = name.upper()
    return (
        upper == PATH_NAME
        or upper in ALLOWED_ENV_NAMES
        or upper.startswith(MACHINE_ENV_PREFIXES)
    )
