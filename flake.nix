{
  description = "Filesystem naming-convention renamer (launchd job on the owner's laptop)";

  outputs = { self, ... }: {
    darwinModules.default = import ./nix/darwin.nix;
  };
}
