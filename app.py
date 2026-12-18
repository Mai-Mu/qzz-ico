from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from queue import Empty, Queue
import sys
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageTk

from favicon_fetch import fetch_icon, normalize_site
from images import TARGET_SIZE, IconResult, fit_image, save_ico, save_original
from windows_shell import configure_windows_process, set_window_icons


BACKGROUND = '#f2f5fb'
PANEL = '#ffffff'
TEXT = '#182644'
MUTED = '#536481'
BORDER = '#dee6f3'
ACCENT = '#214ed3'
SOFT_BLUE = '#e8efff'
ERROR = '#a22b3b'
FONT = 'Microsoft YaHei UI'
LATIN_FONT = 'Segoe UI'
APP_ICON = Path(__file__).with_name('app_icon.ico')


def rounded_surface(
    width: int, height: int, radius: int, border: int, fill: str, stroke: str,
    *, background: str | None = None,
) -> Image.Image:
    samples = 4
    size = (width * samples, height * samples)
    artwork = Image.new('RGBA', size)
    ImageDraw.Draw(artwork).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1), radius=radius * samples,
        fill=fill, outline=stroke, width=border * samples,
    )
    artwork = artwork.resize((width, height), Image.Resampling.LANCZOS)
    if background is not None:
        return Image.alpha_composite(Image.new('RGBA', artwork.size, background), artwork)
    return artwork


def runtime_folder() -> Path:
    entry_point = sys.executable if getattr(sys, 'frozen', False) else __file__
    return Path(entry_point).resolve().parent


def output_filename(site: str) -> str:
    host = urlsplit(site).hostname
    if host is None:
        raise ValueError('无法识别网址的域名。')
    filename = f"{host.replace(':', '-')}.ico"
    if PureWindowsPath(filename).is_reserved():
        return f'site-{filename}'
    return filename


class FaviconApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.folder = runtime_folder()
        self.result: IconResult | None = None
        self.output_path: Path | None = None
        self.preview_photo: ImageTk.PhotoImage | None = None
        self.style_images: list[ImageTk.PhotoImage] = []
        self.replies: Queue[IconResult | str] = Queue()
        self.busy = False
        self.scale = root.winfo_fpixels('1i') / 96
        self.preview_size = self.px(112)

        self.address = tk.StringVar()
        self.source = tk.StringVar(value='—')
        self.source_size = tk.StringVar(value='—')
        self.export_size = tk.StringVar(value='—')
        self.force_256 = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value='保存位置')
        self.target = tk.StringVar(value=str(self.folder))

        root.title('网页图标下载器')
        root.configure(background=BACKGROUND)
        set_window_icons(root, APP_ICON)
        self.configure_styles()
        self.build_widgets()
        root.update_idletasks()
        height = root.winfo_reqheight()
        root.geometry(f'{self.px(548)}x{height}')
        root.minsize(self.px(500), height)
        root.resizable(True, False)
        self.address.trace_add('write', self.address_changed)
        self.entry.bind('<Return>', self.start_fetch)
        self.entry.focus_set()

    def px(self, value: int) -> int:
        return max(1, round(value * self.scale))

    def configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TFrame', background=BACKGROUND)
        style.configure('Panel.TFrame', background=PANEL)
        style.configure('TLabel', background=BACKGROUND, foreground=TEXT, font=(FONT, 10))
        style.configure('Title.TLabel', foreground=TEXT, font=(FONT, 16, 'bold'))
        style.configure('Detail.TLabel', background=PANEL, foreground=TEXT, font=(FONT, 11, 'bold'))
        style.configure('Caption.TLabel', background=PANEL, foreground=MUTED, font=(FONT, 9))
        style.configure('Muted.TLabel', foreground=MUTED, font=(FONT, 9))
        style.configure('Error.TLabel', foreground=ERROR, font=(FONT, 9))
        self.button_style(style, 'Primary', BACKGROUND, PANEL, '#637490', (100, 38), {
            'normal': (ACCENT, ACCENT), 'disabled': ('#e1e8f4', '#e1e8f4'),
            'pressed': ('#183a9f', '#183a9f'), 'active': ('#1c43ba', '#1c43ba'),
            'focus': (ACCENT, '#11276a'),
        })
        self.button_style(style, 'Secondary', BACKGROUND, ACCENT, '#637490', (100, 38), {
            'normal': (PANEL, '#b9caf4'), 'disabled': ('#edf1f8', BORDER),
            'pressed': ('#dbe6ff', '#a4bbfb'), 'active': (SOFT_BLUE, '#afc3ff'),
            'focus': (PANEL, ACCENT),
        })
        self.button_style(style, 'Size', PANEL, TEXT, '#6c7d99', (126, 33), {
            'normal': (PANEL, BORDER), 'disabled': ('#f6f8fc', BORDER),
            'pressed': (SOFT_BLUE, '#c6d6ff'), 'active': ('#f2f6ff', '#c6d6ff'),
            'focus': (PANEL, ACCENT),
        })
        self.button_style(style, 'SelectedSize', PANEL, ACCENT, '#3657a1', (126, 33), {
            'normal': (SOFT_BLUE, '#afc3ff'), 'disabled': (SOFT_BLUE, '#c6d6ff'),
            'pressed': ('#dbe6ff', ACCENT), 'active': ('#dbe6ff', '#a4bbfb'),
            'focus': (SOFT_BLUE, ACCENT),
        })

    def button_style(
        self, style: ttk.Style, name: str, background: str, foreground: str, muted: str,
        size: tuple[int, int], colors: dict[str, tuple[str, str]],
    ) -> None:
        width, height = map(self.px, size)
        images = {}
        for state, (fill, stroke) in colors.items():
            artwork = rounded_surface(
                width, height, self.px(8), self.px(1), fill, stroke, background=background,
            )
            image = ImageTk.PhotoImage(artwork, master=self.root)
            self.style_images.append(image)
            images[state] = image

        element = f'{name}.Rounded'
        style.element_create(
            element, 'image', images['normal'],
            *((state, images[state]) for state in ('disabled', 'pressed', 'focus', 'active')),
            padding=0, sticky='',
        )
        button = f'{name}.TButton'
        style.layout(button, [(element, {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})])
        style.configure(button, background=background, foreground=foreground, font=(FONT, 10, 'bold'))
        style.map(button, foreground=[('disabled', muted)], background=[
            (state, background) for state in ('disabled', 'pressed', 'focus', 'active')
        ])

    def build_widgets(self) -> None:
        p = self.px
        content = ttk.Frame(self.root, padding=(p(20), p(16)))
        content.pack(fill='both', expand=True)
        content.columnconfigure(0, weight=1)

        header = ttk.Frame(content)
        header.grid(row=0, column=0, sticky='ew', pady=(0, p(13)))
        with Image.open(APP_ICON) as icon:
            badge = icon.resize((p(34), p(34)), Image.Resampling.LANCZOS)
        self.brand_image = ImageTk.PhotoImage(badge, master=self.root)
        ttk.Label(header, image=self.brand_image).grid(row=0, column=0, padx=(0, p(9)))
        ttk.Label(header, text='网页图标下载器', style='Title.TLabel').grid(row=0, column=1, sticky='w')

        search = ttk.Frame(content)
        search.grid(row=1, column=0, sticky='ew', pady=(0, p(12)))
        search.columnconfigure(0, weight=1)
        ttk.Label(search, text='网址或域名').grid(row=0, column=0, sticky='w', pady=(0, p(5)))
        self.address_box = tk.Canvas(search, width=p(280), height=p(38), background=BACKGROUND, highlightthickness=0)
        self.address_box.grid(row=1, column=0, sticky='ew', padx=(0, p(8)))
        self.address_background = self.address_box.create_image(0, 0, anchor='nw')
        self.address_photo: ImageTk.PhotoImage | None = None
        self.entry = tk.Entry(
            self.address_box, textvariable=self.address, font=(LATIN_FONT, 11),
            background=PANEL, disabledbackground=PANEL, foreground=TEXT, disabledforeground=MUTED,
            relief='flat', borderwidth=0, highlightthickness=0, insertbackground=TEXT,
            selectbackground=ACCENT, selectforeground=PANEL,
        )
        self.entry.place(x=p(12), y=p(3), relwidth=1, width=-p(24), relheight=1, height=-p(6))
        self.address_box.bind('<Configure>', self.paint_address)
        self.address_box.bind('<Button-1>', lambda _event: self.entry.focus_set())
        self.entry.bind('<FocusIn>', self.paint_address)
        self.entry.bind('<FocusOut>', self.paint_address)
        self.fetch_button = ttk.Button(search, text='获取图标', width=0, style='Primary.TButton', command=self.start_fetch)
        self.fetch_button.grid(row=1, column=1)

        card = tk.Frame(content, background=PANEL, highlightbackground=BORDER, highlightthickness=p(1))
        card.grid(row=2, column=0, sticky='ew')
        panel = ttk.Frame(card, style='Panel.TFrame', padding=(p(12), p(12)))
        panel.pack(fill='x')
        panel.columnconfigure(1, weight=1)
        self.build_preview(panel)

        details = ttk.Frame(panel, style='Panel.TFrame')
        details.grid(row=0, column=1, sticky='ew')
        for column, (label, value) in enumerate((('来源', self.source), ('原图尺寸', self.source_size), ('导出尺寸', self.export_size))):
            details.columnconfigure(column, weight=1, uniform='details')
            ttk.Label(details, text=label, style='Caption.TLabel').grid(row=0, column=column, sticky='w')
            ttk.Label(details, textvariable=value, style='Detail.TLabel').grid(row=1, column=column, sticky='w', pady=(p(1), 0))

        options = ttk.Frame(details, style='Panel.TFrame')
        options.grid(row=2, column=0, columnspan=3, sticky='w', pady=(p(12), 0))
        self.native_size = ttk.Button(
            options, text='原始尺寸', style='Size.TButton', width=0,
            command=lambda: self.choose_size(False), state='disabled',
        )
        self.large_size = ttk.Button(
            options, text='256 × 256', style='Size.TButton', width=0,
            command=lambda: self.choose_size(True), state='disabled',
        )
        self.native_size.grid(row=0, column=0, sticky='ew', padx=(0, p(3)))
        self.large_size.grid(row=0, column=1, sticky='ew', padx=(p(3), 0))

        footer = ttk.Frame(content)
        footer.grid(row=3, column=0, sticky='ew', pady=(p(12), 0))
        footer.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(footer, textvariable=self.status, style='Muted.TLabel', width=1)
        self.status_label.grid(row=0, column=0, sticky='sew', padx=(0, p(9)))
        path_field = tk.Entry(
            footer, textvariable=self.target, state='readonly', relief='flat', borderwidth=0,
            readonlybackground=BACKGROUND, foreground=TEXT, font=(LATIN_FONT, 10), width=1,
            highlightthickness=0, selectbackground=ACCENT, selectforeground=PANEL,
        )
        path_field.grid(row=1, column=0, sticky='new', padx=(0, p(9)), pady=(p(1), 0))
        self.save_original_button = ttk.Button(
            footer, text='保存原图', width=0, command=self.save_source, style='Secondary.TButton', state='disabled',
        )
        self.save_original_button.grid(row=0, column=1, rowspan=2, sticky='e', padx=(0, p(6)))
        self.save_button = ttk.Button(footer, text='保存 ICO', width=0, command=self.save, style='Primary.TButton', state='disabled')
        self.save_button.grid(row=0, column=2, rowspan=2, sticky='e')

    def paint_address(self, _event: tk.Event | None = None) -> None:
        width = self.address_box.winfo_width()
        height = self.address_box.winfo_height()
        if min(width, height) < 2:
            return
        stroke = ACCENT if self.root.focus_get() is self.entry else BORDER
        artwork = rounded_surface(width, height, self.px(8), self.px(1), PANEL, stroke)
        self.address_photo = ImageTk.PhotoImage(artwork, master=self.root)
        self.address_box.itemconfigure(self.address_background, image=self.address_photo)

    def build_preview(self, panel: ttk.Frame) -> None:
        p = self.px
        edge = self.preview_size
        self.preview = tk.Canvas(panel, width=edge, height=edge, highlightthickness=0, background='#eff3fb')
        self.preview.grid(row=0, column=0, padx=(0, p(15)))
        tile = p(10)
        for y in range(0, edge, tile):
            for x in range(0, edge, tile):
                fill = '#e4eaf5' if (x + y) // tile % 2 else '#f5f7fc'
                self.preview.create_rectangle(x, y, x + tile, y + tile, fill=fill, width=0, tags='checker', state='hidden')

        stroke = '#7893c4'
        self.preview.create_rectangle(p(36), p(27), p(76), p(56), width=p(2), outline=stroke, tags='placeholder')
        self.preview.create_oval(p(44), p(33), p(49), p(38), fill=stroke, width=0, tags='placeholder')
        self.preview.create_line(p(37), p(51), p(49), p(43), p(57), p(49), p(65), p(39), p(75), p(46),
                                 fill=stroke, width=p(2), tags='placeholder')
        self.preview.create_text(edge // 2, p(76), text='图标预览', fill=MUTED, font=(FONT, 9), tags='placeholder')
        self.preview_image = self.preview.create_image(edge // 2, edge // 2)

    def show_status(self, text: str, *, error: bool = False) -> None:
        self.status_label.configure(style='Error.TLabel' if error else 'Muted.TLabel')
        self.status.set(text or '保存位置')

    def address_changed(self, *_args: str) -> None:
        self.clear_result()
        self.show_status('')

    def clear_result(self) -> None:
        self.result = None
        self.output_path = None
        self.target.set(str(self.folder))
        self.force_256.set(False)
        self.update_size_buttons()
        self.save_original_button.state(['disabled'])
        self.save_button.state(['disabled'])
        self.preview.itemconfigure(self.preview_image, image='')
        self.preview.itemconfigure('placeholder', state='normal')
        self.preview.itemconfigure('checker', state='hidden')
        self.preview_photo = None
        for field in (self.source, self.source_size, self.export_size):
            field.set('—')

    def start_fetch(self, _event: tk.Event | None = None) -> None:
        if self.busy:
            return
        self.clear_result()
        try:
            site = normalize_site(self.address.get())
            self.output_path = self.folder / output_filename(site)
        except ValueError as error:
            self.show_status(str(error), error=True)
            self.entry.focus_set()
            return

        self.busy = True
        self.entry.configure(state='disabled')
        self.fetch_button.state(['disabled'])
        self.paint_address()
        self.show_status('正在查找图标…')
        Thread(target=self.fetch_in_background, args=(site,), daemon=True).start()
        self.root.after(70, self.check_fetch_result)

    def fetch_in_background(self, site: str) -> None:
        try:
            self.replies.put(fetch_icon(site))
        except ValueError as error:
            self.replies.put(str(error))
        except Exception:
            self.replies.put('获取图标时发生错误，请重试。')

    def check_fetch_result(self) -> None:
        try:
            reply = self.replies.get_nowait()
        except Empty:
            self.root.after(70, self.check_fetch_result)
            return

        self.busy = False
        self.entry.configure(state='normal')
        self.fetch_button.state(['!disabled'])
        self.paint_address()
        if isinstance(reply, str):
            self.clear_result()
            self.show_status(reply, error=True)
            return

        self.result = reply
        self.source.set(reply.source)
        self.source_size.set('SVG 矢量' if reply.is_vector else self.format_size(reply.source_size))
        if reply.original_data and reply.original_extension:
            self.save_original_button.state(['!disabled'])
        self.save_button.state(['!disabled'])
        self.refresh_preview()

    def choose_size(self, force_256: bool) -> None:
        self.force_256.set(force_256)
        self.refresh_preview()

    def update_size_buttons(self) -> None:
        has_choice = self.result is not None and self.result.quality < TARGET_SIZE
        choose_large = self.result is not None and (not has_choice or self.force_256.get())
        choose_native = has_choice and not choose_large
        for button, selected in ((self.native_size, choose_native), (self.large_size, choose_large)):
            button.configure(style='SelectedSize.TButton' if selected else 'Size.TButton')
            button.state(['!disabled' if has_choice else 'disabled'])

    @staticmethod
    def format_size(size: tuple[int, int]) -> str:
        return f'{size[0]} × {size[1]}'

    def refresh_preview(self) -> None:
        if self.result is None:
            return
        output = self.result.export_image(self.force_256.get())
        self.export_size.set(self.format_size(output.size))
        preview = fit_image(output, self.preview_size) if max(output.size) > self.preview_size else output
        self.preview_photo = ImageTk.PhotoImage(preview, master=self.root)
        self.preview.itemconfigure('placeholder', state='hidden')
        self.preview.itemconfigure('checker', state='normal')
        self.preview.itemconfigure(self.preview_image, image=self.preview_photo)
        self.update_size_buttons()
        self.show_status('')

    def save(self) -> None:
        if self.result is None or self.output_path is None:
            return
        output = self.result.export_image(self.force_256.get())
        path = self.output_path
        self.save_file(path, lambda overwrite: save_ico(output, path, overwrite=overwrite))

    def save_source(self) -> None:
        result = self.result
        if result is None or self.output_path is None or not result.original_data or not result.original_extension:
            return
        path = self.output_path.with_name(f'{self.output_path.stem}-original{result.original_extension}')
        self.save_file(path, lambda overwrite: save_original(result.original_data, path, overwrite=overwrite))

    def save_file(self, path: Path, write: Callable[[bool], None]) -> None:
        try:
            try:
                write(False)
            except FileExistsError:
                if not messagebox.askyesno(
                    '确认覆盖', f'“{path.name}” 已存在，是否覆盖？', default='no', parent=self.root,
                ):
                    self.show_status('已取消保存。')
                    return
                write(True)
        except PermissionError:
            self.show_status('无法写入保存目录或文件正在使用。', error=True)
            return
        except OSError as error:
            code = getattr(error, 'winerror', None) or error.errno
            message = f'保存失败（系统错误 {code}）。' if code is not None else '保存失败。'
            self.show_status(message, error=True)
            return
        self.target.set(str(path))
        self.show_status(f'已保存 {path.name}')


def main() -> None:
    configure_windows_process()
    root = tk.Tk()
    FaviconApp(root)
    root.mainloop()


if __name__ == '__main__':
    main()
