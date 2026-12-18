{ config, lib, pkgs, ... }:

let
  cfg = config.programs.compliance;
in {
  options.programs.compliance = {
    enable = lib.mkEnableOption "the compliance review CLI";
    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ./package.nix { };
      description = "Compliance package to install.";
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ cfg.package ];
  };
}
