//! Rezilon Setup: one small window that installs or removes Rezilon for the current user. It never asks for administrator rights.
#![windows_subsystem = "windows"]
mod work;

use eframe::egui::{self, vec2, Align, Color32, CornerRadius, FontId, Layout, ProgressBar, RichText, Stroke};
use std::sync::{mpsc::{channel, Receiver}, Arc};
use work::{Choice, News, Stop};

const PINK: Color32 = Color32::from_rgb(245, 163, 216);
const PURPLE: Color32 = Color32::from_rgb(150, 98, 220);
const DIM: Color32 = Color32::from_rgb(176, 166, 196);
const STEPS: [&str; 8] = ["The program", "Python and its packages", "Her hearing", "Her voice", "\"Hey Reze\"", "Her 3D body", "Her brain", "Checking everything"];

enum Page { Welcome, Working, Finished, Failed(String), Remove, Removed(Result<(), String>) }

struct Setup {
    page: Page, choice: Choice, card: u64, free: f64, ollama: bool, webview: bool, runtime: bool, looked: f64, icon: egui::TextureHandle,
    step: usize, part: f32, text: String, notes: Vec<String>, news: Option<Receiver<News>>, stop: Arc<Stop>, data_too: bool, again: bool, own: Option<String>,
}

impl Setup {
    fn new(cc: &eframe::CreationContext<'_>, removing: bool) -> Self {
        let mut v = egui::Visuals::dark();
        v.panel_fill = Color32::from_rgb(24, 20, 34);
        v.override_text_color = Some(Color32::from_rgb(242, 236, 250));
        v.selection.bg_fill = PURPLE;
        for w in [&mut v.widgets.inactive, &mut v.widgets.hovered, &mut v.widgets.active] { w.corner_radius = CornerRadius::same(9); }
        v.widgets.inactive.weak_bg_fill = Color32::from_rgb(52, 44, 72);
        v.widgets.inactive.bg_fill = Color32::from_rgb(62, 53, 86);
        v.widgets.hovered.weak_bg_fill = Color32::from_rgb(72, 60, 100);
        v.widgets.hovered.bg_stroke = Stroke::new(1.0, PINK);
        cc.egui_ctx.set_visuals(v);
        let i = eframe::icon_data::from_png_bytes(include_bytes!("../icon.png")).expect("the built-in icon");
        let icon = cc.egui_ctx.load_texture("icon", egui::ColorImage::from_rgba_unmultiplied([i.width as usize, i.height as usize], &i.rgba), egui::TextureOptions::LINEAR.with_mipmap_mode(Some(egui::TextureFilter::Linear)));
        let card = work::card_mb();
        let have = work::brain_now();
        let own = have.clone().filter(|b| !["qwen3:8b", "qwen3:4b"].contains(&b.as_str()));
        let brain = if own.is_some() { String::new() } else { have.unwrap_or_else(|| if card >= 7000 { "qwen3:8b" } else { "qwen3:4b" }.to_owned()) };
        Setup { page: if removing { Page::Remove } else { Page::Welcome }, choice: Choice { brain, body: work::home().join("body").exists(), desktop: true, startup: work::starts_with_windows() }, card, free: work::free_gb(), ollama: work::ollama().is_some(), webview: work::webview(), runtime: work::runtime(), looked: 0.0, icon,
                step: 0, part: 0.0, text: String::new(), notes: vec![], news: None, stop: Arc::default(), data_too: false, again: work::home().join("app").exists(), own }
    }

    fn needs(&self) -> f64 { if self.choice.brain == "qwen3:8b" { 8.5 } else { 5.8 } }

    fn begin(&mut self, ctx: &egui::Context) {
        let (tx, rx) = channel();
        self.stop = Arc::default(); self.news = Some(rx); self.notes.clear(); self.step = 0; self.part = 0.0; self.text = "Starting".into(); self.page = Page::Working;
        let (c, stop, ctx) = (self.choice.clone(), self.stop.clone(), ctx.clone());
        std::thread::spawn(move || work::install(c, stop, tx, move || ctx.request_repaint()));
    }

    fn head(&self, ui: &mut egui::Ui, title: &str, under: &str) {
        ui.horizontal(|ui| {
            ui.image((self.icon.id(), vec2(64.0, 64.0)));
            ui.add_space(8.0);
            ui.vertical(|ui| { ui.add_space(6.0); ui.label(RichText::new(title).size(27.0).strong()); ui.label(RichText::new(under).size(14.5).color(DIM)); });
        });
        ui.add_space(16.0);
    }
}

fn big(ui: &mut egui::Ui, text: &str, on: bool) -> bool {
    ui.add_enabled(on, egui::Button::new(RichText::new(text).size(17.0).strong().color(Color32::WHITE)).fill(PURPLE).min_size(vec2(150.0, 42.0))).clicked()
}
fn small(ui: &mut egui::Ui, text: &str) -> bool { ui.add(egui::Button::new(RichText::new(text).size(15.0)).min_size(vec2(110.0, 42.0))).clicked() }

impl eframe::App for Setup {
    fn ui(&mut self, ui: &mut egui::Ui, _: &mut eframe::Frame) {
        let ctx = ui.ctx().clone();
        if let Some(rx) = &self.news {
            let all: Vec<_> = rx.try_iter().collect();
            for n in all { match n {
                News::Step(n, part, text) => { self.step = n; self.part = part; self.text = text; }
                News::Note(n) => self.notes.push(n),
                News::Done => self.page = Page::Finished,
                News::Failed(e) => { self.page = if self.stop.flag.load(std::sync::atomic::Ordering::SeqCst) { Page::Welcome } else { Page::Failed(e) }; }
            } }
        }
        let now = ctx.input(|i| i.time);
        if matches!(self.page, Page::Welcome | Page::Failed(_)) && now - self.looked > 2.0 {       // notices when you have installed what was missing
            self.looked = now; self.ollama = work::ollama().is_some(); self.webview = work::webview(); self.runtime = work::runtime(); self.free = work::free_gb();
            ctx.request_repaint_after(std::time::Duration::from_secs(2));
        }
        let mut go = None;
        #[cfg(feature = "local-test")]      // presses the buttons by itself, so a test can see every page
        {
            let set = |k: &str| std::env::var(k).ok().and_then(|v| v.parse::<f64>().ok());
            ctx.request_repaint_after(std::time::Duration::from_millis(200));
            if let Some(t) = set("PRESS_INSTALL") { if now > t && self.news.is_none() { self.choice.brain = "qwen3:4b".into(); go = Some(1); } }
            if let Some(t) = set("PRESS_STOP") { if now > t && matches!(self.page, Page::Working) && !self.stop.flag.load(std::sync::atomic::Ordering::SeqCst) { go = Some(2); } }
        }
        egui::Frame::new().inner_margin(26.0).show(ui, |ui| {
            ui.style_mut().text_styles.insert(egui::TextStyle::Body, FontId::proportional(15.5));
            ui.style_mut().text_styles.insert(egui::TextStyle::Button, FontId::proportional(15.5));
            ui.spacing_mut().item_spacing.y = 7.0;
            match &self.page {
                Page::Welcome => {
                    self.head(ui, "Rezilon", if self.again { "Update or repair. What she remembers stays." } else { "A voice companion that runs on your own PC." });
                    ui.label(RichText::new("Her brain").strong());
                    let card = if self.card >= 1000 { format!("Your graphics card has {:.0} GB.", self.card as f64 / 1024.0) } else { "No separate graphics card found, so she will answer slowly.".into() };
                    ui.radio_value(&mut self.choice.brain, "qwen3:8b".into(), "Smarter (5.2 GB download, for graphics cards with 8 GB)");
                    ui.radio_value(&mut self.choice.brain, "qwen3:4b".into(), "Lighter (2.5 GB download)");
                    if let Some(b) = &self.own { ui.radio_value(&mut self.choice.brain, String::new(), format!("Keep the one you chose yourself ({b})")); }
                    ui.label(RichText::new(card).size(13.5).color(DIM));
                    ui.add_space(8.0);
                    ui.checkbox(&mut self.choice.body, "Get her 3D body from its creator");
                    ui.label(RichText::new("It comes from github.com/AmyangXYZ/reze-engine and isn't part of Rezilon. By ticking this you accept the makers' terms: don't pass it on, no commercial use, no 18+ content. Without it, she is a small light.").size(13.5).color(DIM));
                    ui.add_space(8.0);
                    ui.checkbox(&mut self.choice.desktop, "Put a shortcut on the desktop");
                    ui.checkbox(&mut self.choice.startup, "Start quietly with Windows");
                    ui.add_space(8.0);
                    if !self.ollama { ui.horizontal(|ui| { ui.label(RichText::new("She needs Ollama, a free program that runs her brain.").color(PINK)); if ui.button("Get Ollama").clicked() { work::open("https://ollama.com/download/windows"); } }); }
                    if !self.webview { ui.horizontal(|ui| { ui.label(RichText::new("She needs Microsoft Edge WebView2 for her window.").color(PINK)); if ui.button("Get WebView2").clicked() { work::open("https://developer.microsoft.com/microsoft-edge/webview2/#download"); } }); }
                    if !self.runtime { ui.horizontal(|ui| { ui.label(RichText::new("She needs Microsoft's Visual C++ runtime (x64).").color(PINK)); if ui.button("Get it from Microsoft").clicked() { work::open("https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist"); } }); }
                    let room = self.free >= self.needs() || self.again;
                    if !room { ui.label(RichText::new(format!("She needs about {:.1} GB of free space. You have {:.1} GB.", self.needs(), self.free)).color(PINK)); }
                    ui.with_layout(Layout::bottom_up(Align::Max), |ui| {
                        ui.horizontal(|ui| ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if big(ui, if self.again { "Update" } else { "Install" }, room && self.ollama && self.webview && self.runtime) { go = Some(1); }
                            ui.with_layout(Layout::left_to_right(Align::Center), |ui| ui.label(RichText::new(format!("Needs about {:.1} GB. Everything she hears stays on this PC.", self.needs())).size(13.5).color(DIM)));
                        }));
                    });
                }
                Page::Working => {
                    self.head(ui, "Setting her up", "You can keep using your PC. This takes a while on slow internet.");
                    for (i, s) in STEPS.iter().enumerate() {
                        if i == 5 && !self.choice.body { continue; }
                        let (mark, color) = if i < self.step { ("Done", Color32::from_rgb(120, 210, 170)) } else if i == self.step { ("Now", PINK) } else { ("", DIM) };
                        ui.horizontal(|ui| { ui.add_sized(vec2(46.0, 20.0), egui::Label::new(RichText::new(mark).size(13.5).color(color))); ui.label(RichText::new(*s).color(if i <= self.step { Color32::from_rgb(242, 236, 250) } else { DIM })); });
                    }
                    ui.add_space(12.0);
                    let known = self.part >= 0.0;
                    ui.add(ProgressBar::new(if known { self.part.clamp(0.0, 1.0) } else { 1.0 }).fill(PURPLE).animate(!known).desired_height(12.0));
                    ui.label(RichText::new(&self.text).size(14.0).color(DIM));
                    if !known { ctx.request_repaint_after(std::time::Duration::from_millis(33)); }
                    ui.with_layout(Layout::bottom_up(Align::Max), |ui| if small(ui, "Stop") { go = Some(2); });
                }
                Page::Finished => {
                    self.head(ui, "She's ready", "Start her, then say \"Hey Reze\".");
                    for t in ["She works offline, except for music and videos.", "Say \"Hey Reze, let's do a video call\" to open the cafe.", "Say \"bye bye\" and she goes back to sleep.", "Close her with the icon next to the clock.", "Her settings and memories are under Rezilon data in the Start menu."] { ui.label(t); }
                    ui.add_space(6.0);
                    for n in &self.notes { ui.label(RichText::new(n).color(PINK)); }
                    ui.with_layout(Layout::bottom_up(Align::Max), |ui| { ui.horizontal(|ui| ui.with_layout(Layout::right_to_left(Align::Center), |ui| { if big(ui, "Start Rezilon", true) { go = Some(3); } if small(ui, "Close") { go = Some(4); } })); });
                }
                Page::Failed(e) => {
                    self.head(ui, "That didn't work", "Nothing is lost. Trying again carries on where it stopped.");
                    egui::ScrollArea::vertical().max_height(230.0).show(ui, |ui| ui.label(e));
                    ui.with_layout(Layout::bottom_up(Align::Max), |ui| { ui.horizontal(|ui| ui.with_layout(Layout::right_to_left(Align::Center), |ui| { if big(ui, "Try again", true) { go = Some(1); } if small(ui, "Copy text") { ctx.copy_text(e.clone()); } if small(ui, "Close") { go = Some(4); } })); });
                }
                Page::Remove => {
                    self.head(ui, "Remove Rezilon", "Her program, voice, hearing and 3D body will be deleted.");
                    ui.checkbox(&mut self.data_too, "Also delete her memories, your notes and settings");
                    ui.label(RichText::new("That can't be undone. Ollama and her brain stay, because other programs may use them. To delete her brain, run: ollama rm qwen3:8b (or qwen3:4b)").size(13.5).color(DIM));
                    ui.with_layout(Layout::bottom_up(Align::Max), |ui| { ui.horizontal(|ui| ui.with_layout(Layout::right_to_left(Align::Center), |ui| { if big(ui, "Remove", true) { go = Some(5); } if small(ui, "Keep her") { go = Some(4); } })); });
                }
                Page::Removed(r) => {
                    match r { Ok(()) => self.head(ui, "Removed", "Thanks for trying her."), Err(e) => { self.head(ui, "Not everything is gone", "Restart the PC and try again."); ui.label(e); } }
                    ui.with_layout(Layout::bottom_up(Align::Max), |ui| if small(ui, "Close") { go = Some(4); });
                }
            }
        });
        match go {
            Some(1) => self.begin(&ctx),
            Some(2) => { self.stop.now(); self.text = "Stopping".into(); }
            Some(3) => match work::start_her() { Ok(()) => ctx.send_viewport_cmd(egui::ViewportCommand::Close), Err(e) => self.page = Page::Failed(e) },
            Some(4) => ctx.send_viewport_cmd(egui::ViewportCommand::Close),
            Some(5) => self.page = Page::Removed(work::remove(self.data_too)),
            _ => {}
        }
    }
    fn clear_color(&self, v: &egui::Visuals) -> [f32; 4] { v.panel_fill.to_normalized_gamma_f32() }
    fn on_exit(&mut self, _: Option<&eframe::glow::Context>) { if matches!(self.page, Page::Working) { self.stop.now(); } }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    #[cfg(feature = "local-test")]
    if args.iter().any(|a| a == "--no-window") { return headless(&args); }
    let removing = args.iter().any(|a| a == "--uninstall");
    let icon = eframe::icon_data::from_png_bytes(include_bytes!("../icon.png")).expect("the built-in icon");
    let options = eframe::NativeOptions { renderer: eframe::Renderer::Glow, centered: true, viewport: egui::ViewportBuilder::default().with_inner_size([640.0, 590.0]).with_resizable(false).with_maximize_button(false).with_icon(icon), ..Default::default() };
    if let Err(e) = eframe::run_native(if removing { "Remove Rezilon" } else { "Rezilon Setup" }, options, Box::new(move |cc| Ok(Box::new(Setup::new(cc, removing))))) {
        use windows::{core::HSTRING, Win32::UI::WindowsAndMessaging::*};
        unsafe { MessageBoxW(None, &HSTRING::from(format!("The setup window couldn't open: {e}")), &HSTRING::from("Rezilon Setup"), MB_ICONERROR); }
    }
}

/// The same work without the window, so tests can run it.
#[cfg(feature = "local-test")]
fn headless(args: &[String]) {
    let has = |a: &str| args.iter().any(|x| x == a);
    if has("--uninstall") { work::log(&format!("REMOVE {:?}", work::remove(has("--data-too")))); return; }
    let (tx, rx) = channel();
    let c = Choice { brain: if has("--small") { "qwen3:4b" } else { "qwen3:8b" }.into(), body: has("--body"), desktop: true, startup: true };
    std::thread::spawn(move || work::install(c, Arc::default(), tx, || {}));
    let mut last = usize::MAX;
    for n in rx { match n {
        News::Step(n, _, t) => if n != last { last = n; work::log(&format!("STEP {n} {t}")); },
        News::Note(n) => work::log(&format!("NOTE {n}")), News::Done => work::log("DONE"), News::Failed(e) => work::log(&format!("FAILED {e}")),
    } }
}
