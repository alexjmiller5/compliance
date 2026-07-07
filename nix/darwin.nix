# nix-darwin module: keep-alive launchd USER agent for the suggest-only
# watcher daemon on the owner's OWN laptop (not the mac mini) — his iCloud-synced
# ~/Desktop and ~/Documents live there. Runs as the login user for Full Disk
# Access. RunAtLoad + KeepAlive (daemon, not a scheduled job).
#
# Things Nix CANNOT do (documented in README):
#   - grant Full Disk Access to the agent's python (TCC is SIP-protected)
{ config, lib, pkgs, ... }:

let
  cfg = config.services.filesystem-naming-convention-renamer;
in
{
  options.services.filesystem-naming-convention-renamer = {
    enable = lib.mkEnableOption "the filesystem naming-convention watcher daemon (suggest-only)";

    user = lib.mkOption {
      type = lib.types.str;
      description = "Login user the job runs as.";
      example = "<user>";
    };

    checkoutDir = lib.mkOption {
      type = lib.types.str;
      description = "Absolute path to the cloned repo (writable, in the user's home).";
      example = "/Users/<user>/Desktop/coding/active-projects/filesystem-naming-convention-renamer";
    };

  };

  config = lib.mkIf cfg.enable {
    launchd.user.agents.filesystem-naming-convention-renamer = {
      serviceConfig = {
        Label = "com.example.filesystem-naming-convention-renamer";
        ProgramArguments = [
          "/bin/bash"
          "${cfg.checkoutDir}/scripts/run.sh"
        ];
        RunAtLoad = true;
        KeepAlive = true;
        ThrottleInterval = 30; # don't hot-loop if the daemon dies at startup
        StandardOutPath = "${cfg.checkoutDir}/data/launchd.log";
        StandardErrorPath = "${cfg.checkoutDir}/data/launchd.err.log";
        EnvironmentVariables = {
          PROJECT_DIR = cfg.checkoutDir;
          PATH = lib.concatStringsSep ":" [
            (lib.makeBinPath [ pkgs.bash pkgs.coreutils ])
            "/etc/profiles/per-user/${cfg.user}/bin"
            "/Users/${cfg.user}/.nix-profile/bin"
            "/usr/bin"
            "/bin"
            "/usr/sbin"
            "/sbin"
          ];
        };
      };
    };
  };
}
