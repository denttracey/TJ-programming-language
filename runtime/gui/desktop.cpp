// Native wxGTK/Wayland and wxMSW controls behind the existing C ABI.
#include "backend.h"
#define TJ_IMAGE_DIMENSIONS_ONLY
#include "image_input.h"
#include <wx/wx.h>
#include <wx/evtloop.h>
#include <wx/listctrl.h>
#include <wx/clipbrd.h>
#include <wx/dnd.h>
#include <wx/file.h>
#include <wx/mstream.h>
#include <deque>
#include <map>
#include <vector>
#include <climits>
#include <memory>
#include <algorithm>

namespace {
struct Paint {
    int op, x, y, w, h, rgb;
    wxString text;
    wxBitmap bitmap;
};
struct Control {
    wxWindow *view;
    int owner, kind, anchor = -1, key = 0, menu = 0, bottom = -1;
    std::vector<Paint> paint;
    wxString last_text;
};
std::map<int, wxFrame *> frames;
std::map<int, std::string> drops;
class FileDropTarget final : public wxFileDropTarget {
    int window;
public:
    explicit FileDropTarget(int id) : window(id) {}
    bool OnDropFiles(wxCoord, wxCoord, const wxArrayString &files) override {
        auto result = drops.find(window);
        if (result == drops.end() || !result->second.empty() ||
            files.empty() || files.size() > TJ_GUI_MAX_FILES)
            return false;
        char paths[TJ_GUI_FILE_REPLY + 1] = {0};
        size_t used = 0;
        for (const wxString &file : files) {
            auto path = file.utf8_str();
            if (!tj_gui_append_path(paths, &used, path.data()))
                return false;
        }
        result->second.assign(paths, used);
        return true;
    }
};
std::map<int, Control> controls;
std::deque<int> pending;
int active, serial;
bool overflow, started;
wxEventLoopBase *loop;
std::string reply;
int next() {
    return serial < INT_MAX - 2 ? ++serial : 0;
}
const char *utf8(const wxString &value) {
    auto bytes = value.utf8_str();
    if (bytes.length() > 4096)
        return nullptr;
    reply.assign(bytes.data() ? bytes.data() : "", bytes.length());
    return reply.c_str();
}
// Each axis is anchored independently against the owning window client size.
void resize_control(Control &control, wxSize available) {
    wxSize size = control.view->GetSize();
    wxPoint origin = control.view->GetPosition();
    if (control.anchor >= 0)
        size.x = std::max(12, std::min(4096, available.x - origin.x - control.anchor));
    if (control.bottom >= 0)
        size.y = std::max(12, std::min(4096, available.y - origin.y - control.bottom));
    if (size != control.view->GetSize())
        control.view->SetSize(size);
}
void enqueue(int value) {
    if (pending.size() < 256)
        pending.push_back(value);
    else
        overflow = true;
}
void click(int id) {
    auto it = controls.find(id);
    if (it != controls.end() && it->second.view->IsShown() && it->second.view->IsEnabled())
        enqueue(id);
}
void forget(int id) {
    drops.erase(id);
    for (auto it = controls.begin(); it != controls.end();) {
        if (it->second.owner == id)
            it = controls.erase(it);
        else
            ++it;
    }
    frames.erase(id);
    if (active == id)
        active = frames.empty() ? 0 : frames.begin()->first;
}
void draw(int id, wxWindow *panel) {
    wxPaintDC dc(panel);
    dc.SetBackground(*wxWHITE_BRUSH);
    dc.Clear();
    auto it = controls.find(id);
    if (it == controls.end())
        return;
    for (const auto &cmd : it->second.paint) {
        wxColour colour(cmd.rgb >> 16, (cmd.rgb >> 8) & 255, cmd.rgb & 255);
        dc.SetPen(wxPen(colour));
        dc.SetBrush(wxBrush(colour));
        dc.SetTextForeground(colour);
        if (cmd.op == 6)
            dc.DrawRectangle(cmd.x, cmd.y, cmd.w, cmd.h);
        if (cmd.op == 7)
            dc.DrawLine(cmd.x, cmd.y, cmd.w, cmd.h);
        if (cmd.op == 8)
            dc.DrawText(cmd.text, cmd.x, cmd.y);
        if (cmd.bitmap.IsOk())
            dc.DrawBitmap(cmd.bitmap, cmd.x, cmd.y, true);
    }
}
bool init() {
    if (started)
        return true;
#ifdef __WXGTK__
    wxSetEnv("GDK_BACKEND", "wayland");
#endif
    wxApp::SetInstance(new wxApp);
    int argc = 0;
    char **argv = nullptr;
    if (!wxEntryStart(argc, argv))
        return false;
    wxTheApp->SetExitOnFrameDelete(false);
    loop = new wxEventLoop;
    wxEventLoopBase::SetActive(loop);
    wxInitAllImageHandlers();
    started = true;
    return true;
}
int create(const wxString &title, int w, int h) {
    if (frames.size() >= 16 || !init())
        return 0;
    int id = next();
    if (!id)
        return 0;
    auto f = new wxFrame(nullptr, wxID_ANY, title);
    auto panel = new wxPanel(f);
    f->SetClientSize(w, h);
    panel->SetSize(f->GetClientSize());
    frames[id] = f;
    active = id;
    f->Bind(wxEVT_CLOSE_WINDOW, [id, f](wxCloseEvent &) {
        if (frames.count(id)) {
            forget(id);
            enqueue(-id - 2);
        }
        f->Destroy();
    });
    f->Bind(wxEVT_SIZE, [id, f, panel](wxSizeEvent &e) {
        if (frames.count(id)) {
            auto size = f->GetClientSize();
            panel->SetSize(size);
            for (auto &pair : controls) {
                auto &c = pair.second;
                if (c.owner == id)
                    resize_control(c, size);
            }
        }
        e.Skip();
    });
    f->Bind(wxEVT_CHAR_HOOK, [id](wxKeyEvent &e) {
        if (e.ControlDown())
            for (auto &pair : controls) {
                auto &c = pair.second;
                if (c.owner == id && c.key && e.GetKeyCode() == c.key - 32) {
                    click(pair.first);
                    return;
                }
            }
        e.Skip();
    });
    f->Show();
    return id;
}
} // namespace
int tj_gui_os_open(const char *t, int w, int h) {
    return !active && create(wxString::FromUTF8(t), w, h);
}
int tj_gui_os_add(int kind, const char *t, int x, int y, int w, int h) {
    if (!active || controls.size() >= 256)
        return -1;
    int id = next();
    if (!id)
        return -1;
    wxWindow *parent = frames.at(active)->GetChildren().GetFirst()->GetData();
    wxString text = wxString::FromUTF8(t);
    wxPoint pos(x, y);
    wxSize size(w, h);
    wxWindow *v = nullptr;
    switch (kind) {
    case 1:
        v = new wxStaticText(parent, wxID_ANY, text, pos, size);
        break;
    case 2:
        v = new wxButton(parent, wxID_ANY, text, pos, size);
        v->Bind(wxEVT_BUTTON, [id](wxCommandEvent &) { click(id); });
        break;
    case 10:
    case 3:
    case 7: {
        auto edit = new wxTextCtrl(parent, wxID_ANY, text, pos, size,
                                   kind == 7    ? wxTE_MULTILINE | wxTE_READONLY
                                   : kind == 10 ? wxTE_MULTILINE
                                                : 0);
        edit->SetMaxLength(4096);
        v = edit;
        break;
    }
    case 4:
        v = new wxCheckBox(parent, wxID_ANY, text, pos, size);
        v->Bind(wxEVT_CHECKBOX, [id](wxCommandEvent &) { click(id); });
        break;
    case 5: {
        auto gauge = new wxGauge(parent, wxID_ANY, 100, pos, size);
        gauge->SetValue(atoi(t));
        v = gauge;
        break;
    }
    case 6:
        v = new wxPanel(parent, wxID_ANY, pos, size);
        v->Bind(wxEVT_PAINT, [id, v](wxPaintEvent &) { draw(id, v); });
        break;
    case 8: {
        auto list = new wxListBox(parent, wxID_ANY, pos, size, wxSplit(text, '\n', '\0'));
        if (list->GetCount())
            list->SetSelection(0);
        list->Bind(wxEVT_LISTBOX, [id](wxCommandEvent &) { click(id); });
        v = list;
        break;
    }
    case 9: {
        auto list = new wxListCtrl(parent, wxID_ANY, pos, size, wxLC_REPORT | wxLC_SINGLE_SEL);
        int row = -1;
        for (auto &line : wxSplit(text, '\n', '\0')) {
            int col = 0;
            for (auto &cell : wxSplit(line, '\t', '\0')) {
                if (row < 0)
                    list->InsertColumn(col, cell);
                else if (!col)
                    list->InsertItem(row, cell);
                else
                    list->SetItem(row, col, cell);
                ++col;
            }
            ++row;
        }
        if (row > 0)
            list->SetItemState(0, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        list->Bind(wxEVT_LIST_ITEM_ACTIVATED, [id](wxListEvent &) { click(id); });
        v = list;
        break;
    }
    default:
        return -1;
    }
    auto inserted = controls.emplace(id, Control{v, active, kind});
    if (kind == 10) {
        inserted.first->second.last_text = text;
        auto editor = static_cast<wxTextCtrl *>(v);
        editor->Bind(wxEVT_TEXT, [id, editor](wxCommandEvent &) {
            auto entry = controls.find(id);
            if (entry == controls.end())
                return;
            auto value = editor->GetValue();
            if (value.utf8_str().length() > 4096) {
                editor->ChangeValue(entry->second.last_text);
                editor->SetInsertionPointEnd();
            } else {
                entry->second.last_text = value;
            }
        });
    }
    return id;
}
int tj_gui_os_set(int id, const char *t) {
    auto it = controls.find(id);
    if (it == controls.end())
        return 0;
    auto c = it->second.view;
    auto s = wxString::FromUTF8(t);
    long n;
    switch (it->second.kind) {
    case 1:
    case 2:
        c->SetLabel(s);
        break;
    case 10:
        it->second.last_text = s;
        [[fallthrough]];
    case 3:
    case 7:
        static_cast<wxTextCtrl *>(c)->ChangeValue(s);
        break;
    case 4:
        if (s != "0" && s != "1")
            return 0;
        static_cast<wxCheckBox *>(c)->SetValue(s == "1");
        break;
    case 5:
        if (!s.ToLong(&n) || n < 0 || n > 100)
            return 0;
        static_cast<wxGauge *>(c)->SetValue(n);
        break;
    case 8: {
        auto l = static_cast<wxListBox *>(c);
        if (!s.ToLong(&n) || n < 0 || (unsigned long)n >= l->GetCount())
            return 0;
        l->SetSelection(n);
        break;
    }
    case 9: {
        auto l = static_cast<wxListCtrl *>(c);
        if (!s.ToLong(&n) || n < 0 || n >= l->GetItemCount())
            return 0;
        l->SetItemState(n, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        l->EnsureVisible(n);
        break;
    }
    default:
        return 0;
    }
    return 1;
}
const char *tj_gui_os_get(int id) {
    auto it = controls.find(id);
    if (it == controls.end())
        return nullptr;
    auto c = it->second.view;
    int n;
    switch (it->second.kind) {
    case 1:
    case 2:
        return utf8(c->GetLabel());
    case 3:
    case 7:
    case 10:
        return utf8(static_cast<wxTextCtrl *>(c)->GetValue());
    case 4:
        n = static_cast<wxCheckBox *>(c)->GetValue();
        break;
    case 5:
        n = static_cast<wxGauge *>(c)->GetValue();
        break;
    case 8:
        n = static_cast<wxListBox *>(c)->GetSelection();
        break;
    case 9:
        n = static_cast<wxListCtrl *>(c)->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        break;
    default:
        return nullptr;
    }
    reply = std::to_string(n);
    return reply.c_str();
}
int tj_gui_os_poll() {
    if (!started)
        return -1;
    for (int i = 0; i < 64 && loop->Pending(); ++i)
        loop->Dispatch();
    wxTheApp->ProcessPendingEvents();
    wxTheApp->ProcessIdle();
    if (overflow)
        return -1;
    while (!pending.empty()) {
        int e = pending.front();
        pending.pop_front();
        if (e < 0 || controls.count(e))
            return e;
    }
    return active ? 0 : -2;
}
void tj_gui_os_close() {
    while (!frames.empty()) {
        auto f = frames.begin()->second;
        forget(frames.begin()->first);
        f->Destroy();
    }
    pending.clear();
    overflow = false;
    if (started)
        wxTheApp->ProcessIdle();
}
int tj_gui_os_command(int op, int id, const char *t, int a, int b, int c, int d, int rgb) {
    auto text = wxString::FromUTF8(t);
    if (op == 1)
        return create(text, a, b);
    if (op == 2 || op == 3) {
        if (!frames.count(id))
            return 0;
        if (op == 2)
            active = id;
        else {
            auto f = frames.at(id);
            forget(id);
            f->Destroy();
        }
        return 1;
    }
    if (op == 9) {
        if (!active || !wxTheClipboard->Open())
            return 0;
        bool ok = wxTheClipboard->SetData(new wxTextDataObject(text));
        wxTheClipboard->Close();
        return ok;
    }
    auto it = controls.find(id);
    if (it == controls.end())
        return 0;
    auto &ctr = it->second;
    auto v = ctr.view;
    auto frame = frames.at(ctr.owner);
    switch (op) {
    case 4:
        if (c < 12 || d < 12)
            return 0;
        v->SetSize(a, b, c, d);
        ctr.anchor = -1;
        ctr.bottom = -1;
        return 1;
    case 10:
        ctr.anchor = a;
        resize_control(ctr, frame->GetClientSize());
        return 1;
    case 23:
        ctr.bottom = a;
        resize_control(ctr, frame->GetClientSize());
        return 1;
    case 22: {
        if (ctr.kind != 8)
            return 0;
        auto list = static_cast<wxListBox *>(v);
        list->Set(wxSplit(text, '\n', '\0'));
        if (list->GetCount())
            list->SetSelection(0);
        return 1;
    }
    case 11:
        v->Enable(a != 0);
        return 1;
    case 12:
        if (ctr.menu)
            frame->GetMenuBar()->FindItem(ctr.menu)->GetMenu()->Destroy(ctr.menu);
        controls.erase(it);
        v->Destroy();
        return 1;
    case 14: {
        if (a < 8 || a > 72)
            return 0;
        auto font = v->GetFont();
        font.SetPointSize(a);
        v->SetFont(font);
        return 1;
    }
    case 15:
        if (!v->IsShown() || !v->IsEnabled())
            return 0;
        v->SetFocus();
        return 1;
    case 16:
        if (ctr.kind != 2 || a < 97 || a > 122)
            return 0;
        ctr.key = a;
        return 1;
    case 17:
        v->Show(a != 0);
        return 1;
    case 18: {
        if (ctr.menu || ctr.kind != 2 || a < 97 || a > 122 || text.empty())
            return 0;
        auto bar = frame->GetMenuBar();
        if (!bar) {
            bar = new wxMenuBar();
            bar->Append(new wxMenu(), "Actions");
            frame->SetMenuBar(bar);
        }
        auto item = bar->GetMenu(0)->Append(wxID_ANY, text + "\tCtrl+" + wxChar(a));
        ctr.menu = item->GetId();
        frame->Bind(wxEVT_MENU, [id](wxCommandEvent &) { click(id); }, ctr.menu);
        return 1;
    }
    case 20:
        v->SetName(text);
        return 1;
    }
    if (ctr.kind != 6)
        return 0;
    if (op == 5) {
        ctr.paint.clear();
        v->Refresh();
        return 1;
    }
    size_t total = 0, images = 0;
    for (auto &entry : controls) {
        total += entry.second.paint.size();
        for (auto &p : entry.second.paint)
            images += p.op == 21;
    }
    if (total >= 512)
        return 0;
    Paint p{op, a, b, c, d, rgb, text, wxNullBitmap};
    if (op == 13 || op == 21) {
        if (c < 1 || d < 1 || c > TJ_IMAGE_DIM || d > TJ_IMAGE_DIM)
            return 0;
        wxImage image;
        if (op == 13) {
            if (c * d > 682 || strlen(t) != (size_t)c * d * 6)
                return 0;
            image.Create(c, d);
            for (int i = 0; i < c * d * 3; ++i) {
                unsigned char hi = t[2 * i], lo = t[2 * i + 1];
                if (!isxdigit(hi) || !isxdigit(lo))
                    return 0;
                char pair[] = {char(hi), char(lo), 0};
                image.GetData()[i] = strtol(pair, nullptr, 16);
            }
        } else {
            if (images >= 16)
                return 0;
            wxFile file(text);
            if (!file.IsOpened() || file.GetKind() != wxFILE_KIND_DISK)
                return 0;
            auto n = file.Length();
            if (n < 4 || n > TJ_IMAGE_LIMIT)
                return 0;
            std::vector<unsigned char> data(n);
            int iw, ih;
            if (file.Read(data.data(), n) != n || !tj_img_dimensions(data.data(), n, &iw, &ih))
                return 0;
            wxMemoryInputStream stream(data.data(), n);
            if (!image.LoadFile(stream) || image.GetWidth() != iw || image.GetHeight() != ih)
                return 0;
        }
        p.bitmap = wxBitmap(image.Scale(c, d));
        if (!p.bitmap.IsOk())
            return 0;
    } else if (op != 6 && op != 7 && op != 8)
        return 0;
    ctr.paint.push_back(p);
    v->Refresh();
    return 1;
}
const char *tj_gui_os_query(int op, int id, const char *t) {
    if (op == 11) {
        auto frame = frames.find(id);
        if (frame == frames.end())
            return nullptr;
        auto result = drops.emplace(id, "");
        if (result.second) {
            auto child = frame->second->GetChildren().GetFirst();
            if (child)
                child->GetData()->SetDropTarget(new FileDropTarget(id));
        }
        reply.swap(result.first->second);
        result.first->second.clear();
        return reply.c_str();
    }
    if (op == 8) {
#ifdef __WXMSW__
        return "win32";
#else
        return "wayland";
#endif
    }
    if (op == 7) {
        reply = std::to_string(active);
        return reply.c_str();
    }
    if (!started || !active)
        return nullptr;
    if (op == 5 || op == 9) {
        if (!frames.count(id))
            return nullptr;
        auto f = frames.at(id);
        auto s = f->GetClientSize();
        reply = op == 5 ? std::to_string(s.x) + " " + std::to_string(s.y)
                        : std::to_string(int(f->GetContentScaleFactor() * 1000));
        return reply.c_str();
    }
    if (op == 6) {
        wxClientDC dc(frames.at(active));
        auto font = frames.at(active)->GetFont();
        font.SetPointSize(id ? id : 14);
        dc.SetFont(font);
        reply = std::to_string(dc.GetTextExtent(wxString::FromUTF8(t)).x);
        return reply.c_str();
    }
    if (op == 1) {
        if (!wxTheClipboard->Open())
            return nullptr;
        wxTextDataObject data;
        wxTheClipboard->GetData(data);
        wxTheClipboard->Close();
        return utf8(data.GetText());
    }
    if (op == 3) {
        wxDirDialog dlg(frames.at(active), wxString::FromUTF8(t));
        return dlg.ShowModal() == wxID_OK ? utf8(dlg.GetPath()) : "";
    }
    if (op == 2 || op == 4 || op == 10) {
        long style = op == 4 ? wxFD_SAVE | wxFD_OVERWRITE_PROMPT : wxFD_OPEN | wxFD_FILE_MUST_EXIST;
        if (op == 10)
            style |= wxFD_MULTIPLE;
        wxFileDialog dlg(frames.at(active), wxString::FromUTF8(t), "", "", "*.*", style);
        if (dlg.ShowModal() != wxID_OK)
            return "";
        if (op != 10)
            return utf8(dlg.GetPath());
        wxArrayString selected;
        dlg.GetPaths(selected);
        if (selected.size() > TJ_GUI_MAX_FILES)
            return nullptr;
        static char paths[TJ_GUI_FILE_REPLY + 1];
        paths[0] = '\0';
        size_t used = 0;
        for (const wxString &path : selected) {
            auto encoded = path.utf8_str();
            if (!tj_gui_append_path(paths, &used, encoded.data()))
                return nullptr;
        }
        return paths;
    }
    return nullptr;
}
