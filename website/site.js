"use strict";
// Load the original YouTube player only after the visitor requests it.
document.querySelectorAll("button[data-video]").forEach(button => {
  button.addEventListener("click", () => {
    const player = document.createElement("iframe");
    player.src = "https://www.youtube-nocookie.com/embed/" + button.dataset.video;
    player.title = button.getAttribute("aria-label");
    player.allow = "encrypted-media; picture-in-picture; fullscreen";
    player.allowFullscreen = true;
    player.referrerPolicy = "strict-origin-when-cross-origin";
    button.replaceWith(player);
  });
});
