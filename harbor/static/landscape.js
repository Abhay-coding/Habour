function landscape() {
  const el = document.querySelector("canvas");
  if (!el) return;
  const c = el.getContext("2d"),
    w = 1600,
    h = 360;
  el.width = w;
  el.height = h;
  let seed = 87;
  const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  function gradient(y, y2, ...colors) {
    const g = c.createLinearGradient(0, y, 0, y2);
    colors.forEach((color, i) =>
      g.addColorStop(i / (colors.length - 1), color),
    );
    c.fillStyle = g;
    c.fillRect(0, y, w, y2 - y);
  }
  gradient(0, 260, "#448e99", "#92c7c0", "#fbdba8", "#ffaf79");
  let glow = c.createRadialGradient(1150, 143, 30, 1150, 143, 350);
  glow.addColorStop(0, "#fff3bbcc");
  glow.addColorStop(1, "#ffbb7000");
  c.fillStyle = glow;
  c.fillRect(0, 0, w, h);
  c.fillStyle = "#fff6c9";
  c.beginPath();
  c.arc(1150, 142, 48, 0, 7);
  c.fill();
  for (let i = 0; i < 90; i++) {
    c.fillStyle = "#ffefd82b";
    c.fillRect(rand() * w, rand() * 180, 10 + rand() * 180, 1 + rand() * 2);
  }
  function pine(x, y, s) {
    c.fillRect(x - s * 0.009, y - s, s * 0.018, s);
    for (let j = 1; j < 14; j++) {
      let b = y - s + (j * s) / 15,
        r = s * (0.018 + 0.009 * j) * (0.65 + rand() * 0.45);
      c.beginPath();
      c.moveTo(x, b - 0.12 * s);
      c.lineTo(x + r, b);
      c.lineTo(x, b - s * 0.03);
      c.lineTo(x - r, b);
      c.fill();
    }
  }
  function ridge(color, heights, trees = 0) {
    c.fillStyle = color;
    let n = 0;
    for (let x = 0; x < w; x++) {
      let f = (x / w) * (heights.length - 1),
        k = Math.floor(f);
      n = n * 0.96 + (rand() - 0.5) * 4;
      let y =
        heights[k] +
        (heights[k + 1] - heights[k]) * (f - k) +
        n +
        Math.sin(x * 0.05) * 3;
      c.fillRect(x, y, 1, h);
      if (trees && rand() < 0.52)
        pine(x, y + 3, trees * (0.15 + rand() * 0.85));
    }
  }
  ridge(
    "#749b99",
    [
      20, 100, 60, 130, 84, 155, 110, 183, 132, 172, 123, 160, 186, 130, 164,
      90, 42,
    ],
  );
  ridge(
    "#437d82",
    [
      90, 90, 125, 90, 60, 125, 155, 180, 145, 199, 180, 218, 196, 153, 125,
      115, 85,
    ],
    9,
  );
  ridge(
    "#235961",
    [60, 90, 110, 110, 160, 141, 172, 209, 179, 211, 235, 231, 218, 190, 150],
    21,
  );
  gradient(244, h, "#92c2b5", "#4c9296", "#144853");
  for (let i = 0; i < 800; i++) {
    let x = rand() * w,
      y = 244 + rand() * 120;
    c.fillStyle = Math.abs(x - 1130) < rand() * 120 ? "#ffe5aa96" : "#c3efda48";
    c.fillRect(x, y, rand() * 50, rand() * 2);
  }
  ridge(
    "#123f46",
    [
      50, 70, 95, 110, 135, 165, 190, 212, 240, 271, 371, 438, 455, 340, 280,
      246, 190,
    ],
    41,
  );
  ridge(
    "#08292f",
    [
      90, 100, 125, 138, 143, 181, 201, 231, 286, 309, 400, 500, 490, 410, 340,
      310, 274,
    ],
    78,
  );
  for (let i = 0; i < 55; i++)
    pine(1430 + rand() * 170, 390, 80 + rand() * 220);
  for (let i = 0; i < 8; i++) {
    let x = 870 + rand() * 180,
      y = 34 + rand() * 62;
    c.strokeStyle = "#1a4346";
    c.lineWidth = 2;
    c.beginPath();
    c.moveTo(x - 9, y - 4);
    c.lineTo(x, y);
    c.lineTo(x + 7, y - 5);
    c.stroke();
  }
}
