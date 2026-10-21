{
  description = "Compliance filesystem prototype";

  outputs = { self, ... }: {
    darwinModules.default = import ./nix/darwin.nix;
  };
}
