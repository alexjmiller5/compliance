{ lib, python3, nodejs, writeShellApplication }:

writeShellApplication {
  name = "compliance";
  runtimeInputs = [ nodejs ];
  text = ''
    export PYTHONPATH=${./src}
    exec ${lib.getExe python3} -m compliance.cli "$@"
  '';
  meta = {
    description = "Ad hoc compliance review CLI";
    platforms = lib.platforms.darwin;
    mainProgram = "compliance";
  };
}
