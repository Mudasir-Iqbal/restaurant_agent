import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp, Bot, ChefHat, CircleHelp, Clock3, Leaf, MessageCircle,
  Plus, Minus, RotateCcw, Send, ShieldCheck, ShoppingBag, ShoppingCart, Trash2, X, Sparkles, Utensils, ChevronDown
} from "lucide-react";
import { CartLine, getHealth, getMenu, getSession, MenuItem, MenuOption, resetSession, sendMessage } from "./lib/api";

type Message = { role: "assistant" | "user"; text: string; time: string; options?: MenuOption[] };
const starter: Message[] = [
  { role: "assistant", text: "Assalam-o-alaikum! Welcome to Urban Tandoor. I'm your virtual waiter. Tell me what you're craving and I'll help you build a delicious order.", time: "Now" },
];
const money = (value: number) => "PKR " + value.toLocaleString("en-PK");

function App() {
  const [branch, setBranch] = useState("PECHS");
  const [messages, setMessages] = useState<Message[]>(starter);
  const [input, setInput] = useState("");
  const [chatLanguage, setChatLanguage] = useState<"en" | "roman_urdu">(() => (localStorage.getItem("urban-tandoor-chat-language") as "en" | "roman_urdu") || "en");
  const [cart, setCart] = useState<CartLine[]>([]);
  const [subtotal, setSubtotal] = useState(0);
  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [dbReady, setDbReady] = useState(false);
  const [sending, setSending] = useState(false);
  const [cartOpen, setCartOpen] = useState(false);
  const [chatStage, setChatStage] = useState("ordering");
  const [activeCategory, setActiveCategory] = useState("All");
  const [{ sessionId, sessionToken }] = useState(() => {
    const idKey = "urban-tandoor-session";
    const tokenKey = "urban-tandoor-session-token";
    let id = localStorage.getItem(idKey);
    let token = localStorage.getItem(tokenKey);
    // Rotate legacy sessions that were created without a private credential.
    if (!id || !token) {
      id = crypto.randomUUID();
      const bytes = crypto.getRandomValues(new Uint8Array(32));
      token = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
      localStorage.setItem(idKey, id);
      localStorage.setItem(tokenKey, token);
    }
    return { sessionId: id, sessionToken: token };
  });
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    getHealth().then(data => setDbReady(Boolean(data.database))).catch(() => setDbReady(false));
    getMenu(branch).then(setMenu).catch(() => setMenu([]));
  }, [branch]);

  useEffect(() => {
    getSession(sessionId, sessionToken).then(data => {
      setCart(data.cart || []);
      setSubtotal(data.subtotal_pkr || 0);
      setChatStage(data.stage || "ordering");
      if (data.history?.length) setMessages(data.history.map(item => ({ role: item.role as "assistant" | "user", text: item.text, time: "Earlier" })));
    }).catch(() => undefined);
  }, [sessionId, sessionToken]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, sending]);

  const categories = useMemo(() => ["All", ...Array.from(new Set(menu.map(item => item.category)))], [menu]);
  const visibleMenu = useMemo(
    () => activeCategory === "All" ? menu.slice(0, 8) : menu.filter(item => item.category === activeCategory).slice(0, 8),
    [menu, activeCategory]
  );

  async function submit(text = input, selectedBranch = branch) {
    const value = text.trim();
    if (!value || sending) return;
    setInput("");
    setMessages(current => [...current, { role: "user", text: value, time: "Now" }]);
    setSending(true);
    try {
      const result = await sendMessage(sessionId, sessionToken, value, selectedBranch, chatLanguage);
      setCart(result.cart || []);
      setSubtotal(result.subtotal_pkr || 0);
      setChatStage(result.stage || "ordering");
      setMessages(current => [...current, { role: "assistant", text: result.reply, time: "Now", options: result.options || [] }]);
    } catch (error) {
      setMessages(current => [...current, { role: "assistant", text: error instanceof Error ? error.message : "Something went wrong. Please try again.", time: "Now" }]);
    } finally {
      setSending(false);
      // Keep desktop ordering fast; on phones dismiss the keyboard so the reply is visible.
      if (window.matchMedia("(max-width: 600px)").matches) inputRef.current?.blur();
      else inputRef.current?.focus();
    }
  }

  function changeCartQuantity(line: CartLine, quantity: number) {
    if (sending) return;
    if (quantity <= 0) void submit("remove " + line.name);
    else void submit("set quantity " + quantity + " " + line.name);
  }

  async function startFresh() {
    await resetSession(sessionId, sessionToken);
    setMessages(starter);
    setCart([]);
    setSubtotal(0);
    setChatStage("ordering");
  }

  const quickPrompts = ["Show me the menu", "Chicken Biryani", "What do you recommend?"];
  const contextualReplies = chatStage === "awaiting_recommendation" || chatStage === "awaiting_dessert"
    ? ["Yes, add it", "No, thanks"]
    : [];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Utensils size={21} /></div><div><strong>URBAN TANDOOR</strong><span>Kitchen & Grill</span></div></div>
        <div className="sidebar-label">WORKSPACE</div>
        <button className="nav-item active"><MessageCircle size={18} /><span>AI Waiter</span><span className="nav-dot" /></button>
        <button className="nav-item" onClick={() => submit("Show me the menu")}><Utensils size={18} /><span>Explore menu</span></button>
        <div className="sidebar-divider" />
        <div className="sidebar-label">YOUR EXPERIENCE</div>
        <div className="sidebar-tip"><div className="tip-icon"><Sparkles size={17} /></div><strong>Your personal waiter</strong><p>Thoughtful suggestions, easy ordering, and a little extra care with every meal.</p></div>
        <div className="sidebar-bottom"><div className="avatar">UT</div><div><strong>Guest session</strong><span>Online ordering</span></div><ChevronDown size={15} /></div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumb">Workspace <span>/</span> <strong>AI Waiter</strong></div>
          <div className="topbar-right">
            <div className={"db-status " + (dbReady ? "connected" : "disconnected")}><span />{dbReady ? "Database connected" : "Database offline"}</div>
            <div className="branch-select"><span className="branch-pin">⌖</span><select value={branch} disabled={sending} onChange={e => { const nextBranch = e.target.value; setBranch(nextBranch); void submit("Please update my order for the " + nextBranch + " branch.", nextBranch); }}><option>PECHS</option><option>Gulshan-e-Iqbal</option></select></div>
          </div>
        </header>

        <div className="content-grid">
          <section className="chat-column">
            <div className="welcome-card">
              <div className="welcome-copy">
                <div className="eyebrow"><span /> YOUR TABLE, YOUR TASTE</div>
                <h1>Good food starts<br />with a <em>conversation.</em></h1>
                <p>Your personal waiter is ready. Ask about dishes, get pairing ideas, and place your order without the wait.</p>
                <div className="welcome-meta"><span><Clock3 size={14} /> Made fresh to order</span><span><ShieldCheck size={14} /> Order confirmation required</span></div>
              </div>
              <div className="food-art" aria-hidden="true"><div className="food-glow" /><div className="food-plate"><div className="food-rice">🍛</div><div className="food-leaf">🌿</div></div><div className="food-tag"><Sparkles size={13} /> Chef's warmth, served</div></div>
            </div>

            <div className="chat-heading"><div><span className="section-kicker">LET'S TALK FOOD</span><h2>Your conversation</h2></div><div className="chat-heading-actions"><div className="language-toggle" role="group" aria-label="Chat language"><button type="button" className={chatLanguage === "roman_urdu" ? "selected" : ""} onClick={() => { setChatLanguage("roman_urdu"); localStorage.setItem("urban-tandoor-chat-language", "roman_urdu"); }}>Roman Urdu</button><button type="button" className={chatLanguage === "en" ? "selected" : ""} onClick={() => { setChatLanguage("en"); localStorage.setItem("urban-tandoor-chat-language", "en"); }}>English</button></div><button className="icon-button" title="Start a fresh conversation" onClick={startFresh}><RotateCcw size={16} /></button></div></div>
            <div className="chat-window">
              {messages.map((message, index) => (
                <div className={"message-row " + message.role} key={index}>
                  {message.role === "assistant" && <div className="bot-avatar"><Bot size={17} /></div>}
                  <div className="message-content"><div className="message-bubble">{message.text.split("\n").map((line, i) => <span key={i}>{line}{i < message.text.split("\n").length - 1 && <br />}</span>)}</div>{message.options?.length ? <div className="quick-prompts option-prompts">{message.options.map(option => <button key={option.id} type="button" disabled={sending} onClick={() => { setMessages(current => current.map(entry => ({ ...entry, options: [] }))); void submit("select menu item:" + option.id); }}>{option.name} · {money(option.price_pkr)}<ArrowUp size={13} /></button>)}</div> : null}<span className="message-time">{message.time}</span></div>
                  {message.role === "user" && <div className="user-avatar">Y</div>}
                </div>
              ))}
              {sending && <div className="message-row assistant"><div className="bot-avatar"><Bot size={17} /></div><div className="typing"><i /><i /><i /></div></div>}
              <div ref={bottomRef} />
            </div>
            {messages.length === 1 && <div className="quick-prompts">{quickPrompts.map(prompt => <button key={prompt} onClick={() => submit(prompt)}>{prompt}<ArrowUp size={13} /></button>)}</div>}
            {contextualReplies.length > 0 && <div className="quick-prompts">{contextualReplies.map(prompt => <button key={prompt} onClick={() => submit(prompt)} disabled={sending}>{prompt}<ArrowUp size={13} /></button>)}</div>}
            <form className="composer" onSubmit={e => { e.preventDefault(); submit(); }}>
              <input ref={inputRef} value={input} onChange={e => setInput(e.target.value)} placeholder="Ask your waiter anything..." disabled={sending} enterKeyHint="send" autoComplete="off" />
              <button type="submit" disabled={!input.trim() || sending}><Send size={17} /></button>
            </form>
            <div className="composer-note"><ShieldCheck size={12} /> Your order is only placed after you confirm it.</div>

            <div className="menu-preview">
              <div className="menu-heading"><div><span className="section-kicker">A LITTLE INSPIRATION</span><h2>Explore the menu</h2></div><span className="menu-count">{menu.length} available items</span></div>
              <div className="category-tabs">{categories.slice(0, 6).map(category => <button className={activeCategory === category ? "selected" : ""} key={category} onClick={() => setActiveCategory(category)}>{category}</button>)}</div>
              <div className="menu-cards">{visibleMenu.slice(0, 4).map((item, index) => <button className="menu-card" key={item.id} onClick={() => submit("Add " + item.name)}><div className={"menu-thumb thumb-" + (index % 4)}>{index % 2 === 0 ? "🍽️" : "🥘"}</div><div className="menu-card-info"><strong>{item.name}</strong><span>{item.category}</span><b>{money(item.price_pkr)}</b></div><span className="add-circle"><Plus size={15} /></span></button>)}</div>
            </div>
          </section>

          <aside className="order-column">
            <div className="order-card">
              <div className="order-title"><div><span className="section-kicker">YOUR SELECTION</span><h2>Current order</h2></div><div className="bag-count"><ShoppingBag size={17} /><span>{cart.reduce((sum, item) => sum + item.quantity, 0)}</span></div></div>
              <div className="order-branch"><span className="branch-pin">⌖</span><div><strong>{branch}</strong><small>Selected branch</small></div><span className="open-pill">Available</span></div>
              {cart.length === 0 ? <div className="empty-order"><div className="empty-illustration"><ShoppingBag size={25} /></div><strong>Your order starts here</strong><p>Tell your waiter what you're craving. Your selections will appear here.</p></div> : <div className="cart-lines">{cart.map(line => <div className="cart-line" key={line.menu_item_id}><div className="cart-line-main"><strong>{line.name}</strong><small>{money(line.unit_price_pkr)} each</small><div className="quantity-control"><button type="button" aria-label={"Decrease " + line.name} disabled={sending} onClick={() => changeCartQuantity(line, line.quantity - 1)}><Minus size={13}/></button><span>{line.quantity}</span><button type="button" aria-label={"Increase " + line.name} disabled={sending} onClick={() => changeCartQuantity(line, line.quantity + 1)}><Plus size={13}/></button><button type="button" className="remove-line" aria-label={"Remove " + line.name} disabled={sending} onClick={() => changeCartQuantity(line, 0)}><Trash2 size={13}/></button></div></div><b>{money(line.quantity * line.unit_price_pkr)}</b></div>)}</div>}
              <div className="order-divider" />
              <div className="total-row"><span>Subtotal</span><strong>{money(subtotal)}</strong></div>
              <div className="total-row muted"><span>Taxes & delivery</span><span>Calculated at checkout</span></div>
              <button className="checkout-button" onClick={() => submit("confirm order")} disabled={cart.length === 0}>Confirm order <ArrowUp size={16} /></button>
              <p className="order-footnote"><ShieldCheck size={13} /> Nothing is submitted until you confirm.</p>
            </div>
            <div className="help-card"><div className="help-icon"><CircleHelp size={18} /></div><div><strong>Need a hand?</strong><p>Your waiter can help with menu questions, recommendations, and order changes.</p><button onClick={() => submit("I need help")}>Ask the waiter <ArrowUp size={13} /></button></div></div>
            <div className="trust-row"><span><Leaf size={14} /> Freshly prepared</span><span><ChefHat size={14} /> Kitchen crafted</span></div>
          </aside>
        </div>
        <button className="mobile-cart-trigger" type="button" onClick={() => setCartOpen(true)} aria-label="Open your cart">
          <span className="mobile-cart-icon"><ShoppingCart size={19}/><i>{cart.reduce((sum, item) => sum + item.quantity, 0)}</i></span>
          <span className="mobile-cart-label"><strong>Your cart</strong><small>{cart.length ? cart.reduce((sum, item) => sum + item.quantity, 0) + " items" : "Ready when you are"}</small></span>
          <strong className="mobile-cart-total">{money(subtotal)}</strong>
          <span className="mobile-cart-open">View <ArrowUp size={14}/></span>
        </button>
        {cartOpen && <div className="cart-sheet-backdrop" role="presentation" onMouseDown={e => { if (e.target === e.currentTarget) setCartOpen(false); }}>
          <section className="cart-sheet" role="dialog" aria-modal="true" aria-label="Your shopping cart">
            <div className="cart-sheet-handle"/>
            <div className="cart-sheet-heading"><div><span className="section-kicker">READY WHEN YOU ARE</span><h2>Your cart <span>{cart.reduce((sum, item) => sum + item.quantity, 0)}</span></h2></div><button type="button" className="icon-button" aria-label="Close cart" onClick={() => setCartOpen(false)}><X size={19}/></button></div>
            {cart.length === 0 ? <div className="sheet-empty"><ShoppingBag size={30}/><strong>Your cart is waiting</strong><p>Add a favourite dish and it will show up here.</p></div> : <div className="sheet-cart-lines">{cart.map(line => <div className="sheet-cart-line" key={line.menu_item_id}><div className="sheet-item-copy"><strong>{line.name}</strong><small>{money(line.unit_price_pkr)} each</small><div className="quantity-control"><button type="button" aria-label={"Decrease " + line.name} disabled={sending} onClick={() => changeCartQuantity(line, line.quantity - 1)}><Minus size={14}/></button><span>{line.quantity}</span><button type="button" aria-label={"Increase " + line.name} disabled={sending} onClick={() => changeCartQuantity(line, line.quantity + 1)}><Plus size={14}/></button><button type="button" className="remove-line" aria-label={"Remove " + line.name} disabled={sending} onClick={() => changeCartQuantity(line, 0)}><Trash2 size={14}/></button></div></div><strong className="sheet-line-total">{money(line.quantity * line.unit_price_pkr)}</strong></div>)}</div>}
            <div className="sheet-subtotal"><span>Subtotal</span><strong>{money(subtotal)}</strong></div>
            <button type="button" className="checkout-button" disabled={!cart.length || sending} onClick={() => { setCartOpen(false); void submit("confirm order"); }}>Confirm order <ArrowUp size={16}/></button>
            <p className="order-footnote"><ShieldCheck size={13}/> Nothing is submitted until you confirm.</p>
          </section>
        </div>}
        <footer className="footer"><span>© 2026 Urban Tandoor & Grill</span><span>Made for good food and good company.</span></footer>
      </main>
    </div>
  );
}
export default App;