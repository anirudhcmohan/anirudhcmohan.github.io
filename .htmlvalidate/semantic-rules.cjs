const { Rule } = require("html-validate");

class NoH3InLink extends Rule {
  documentation() {
    return {
      description: "Disallow <h3> elements nested inside <a> links (e.g., legacy logo headings).",
    };
  }

  setup() {
    this.on("tag:ready", (event) => {
      const { target } = event;
      if (target.tagName !== "h3") {
        return;
      }
      if (target.closest("a")) {
        this.report(target, "<h3> must not be nested inside <a>; use <nav> with <a class=\"nav-brand\"> instead");
      }
    });
  }
}

class NoConsecutiveBr extends Rule {
  documentation() {
    return {
      description: "Disallow consecutive <br> elements used as paragraph spacers.",
    };
  }

  setup() {
    this.on("dom:ready", (event) => {
      const { document } = event;
      const walk = (node) => {
        let sawBr = false;
        for (const child of node.childNodes || []) {
          if (child.nodeType === 1) {
            if (child.tagName === "br") {
              if (sawBr) {
                this.report(child, "Consecutive <br> elements are not allowed; use discrete <p> elements instead");
              } else {
                sawBr = true;
              }
            } else {
              sawBr = false;
              walk(child);
            }
          } else if (child.nodeType === 3) {
            if (child.textContent && child.textContent.trim().length > 0) {
              sawBr = false;
            }
          }
        }
      };
      walk(document.root);
    });
  }
}

class NoDeprecatedClasses extends Rule {
  documentation() {
    return {
      description: "Disallow deprecated non-semantic writing classes (.writing-section-lead, .writing-caption).",
    };
  }

  setup() {
    const deprecated = new Set(["writing-section-lead", "writing-caption"]);
    this.on("attr", (event) => {
      if (event.key !== "class" || !event.value) {
        return;
      }
      const classes = String(event.value).trim().split(/\s+/);
      for (const cls of classes) {
        if (deprecated.has(cls)) {
          this.report(
            event.target,
            `Deprecated class ".${cls}" is not allowed; use semantic HTML elements (<h2>, <figure>/<figcaption>) instead`
          );
        }
      }
    });
  }
}

module.exports = {
  name: "semantic",
  rules: {
    "semantic/no-h3-in-link": NoH3InLink,
    "semantic/no-consecutive-br": NoConsecutiveBr,
    "semantic/no-deprecated-classes": NoDeprecatedClasses,
  },
};
