// Shared Marp configuration for local builds and CI.
// Output formats (pdf/pptx/html) are selected via package.json scripts.
export default {
  allowLocalFiles: true,
  html: true,
  themeSet: ['./slides/themes'],
  options: {
    looseYAML: true,
  },
};
