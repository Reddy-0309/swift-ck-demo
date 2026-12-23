// The package has types for the full build only. The light build has the same interface.
declare module "hls.js/light" {
  export * from "hls.js";
  export { default } from "hls.js";
}
