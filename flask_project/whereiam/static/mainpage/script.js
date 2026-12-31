const slider = document.querySelector('.background-slider');
let background = 0;
function changeBackground() {
    background = background % 4 + 1;
    slider.style.backgroundImage = 'url(/static/mainpage/image' + background + '.jpg)';
}
changeBackground();
if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    setInterval(changeBackground, 10000);
}
