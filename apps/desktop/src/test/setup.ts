import "@testing-library/jest-dom/vitest";

// jsdom 未实现 scrollIntoView：组件里高亮项自动滚进可视区依赖它，补一个空实现
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}
