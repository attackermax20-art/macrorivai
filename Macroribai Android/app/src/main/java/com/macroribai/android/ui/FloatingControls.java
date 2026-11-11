package com.macroribai.android.ui;

import android.content.Intent;
import android.app.NotificationManager;
import android.app.NotificationChannel;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.view.*;
import android.widget.*;
import com.macroribai.android.data.AttackStore;
import com.macroribai.android.service.*;
import java.util.List;

/** Small Accessibility overlay; the rest of the display stays available to the game. */
public final class FloatingControls {
    private static FloatingControls current;
    private final MacroAccessibilityService service;
    private final WindowManager wm;
    private final LinearLayout root,actions;
    private final TextView status;
    private final WindowManager.LayoutParams layout;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private int selected;
    private Button attackButton,playButton;
    public static void show() {if(current==null&&MacroAccessibilityService.instance()!=null)current=new FloatingControls(MacroAccessibilityService.instance());}
    public static void hide() {if(current!=null){current.handler.removeCallbacksAndMessages(null);try{current.wm.removeView(current.root);}catch(IllegalArgumentException ignored){}current=null;}}
    private FloatingControls(MacroAccessibilityService svc) {
        service=svc;wm=svc.getSystemService(WindowManager.class);root=Ui.column(svc);root.setPadding(8,8,8,8);
        GradientDrawable bg=new GradientDrawable();bg.setColor(0xef172635);bg.setCornerRadius(Ui.dp(svc,16));root.setBackground(bg);
        TextView grip=Ui.text(svc,"Ⓜ  Macroribai · drag to move",12,Color.WHITE);root.addView(grip);
        layout=new WindowManager.LayoutParams(Ui.dp(svc,228),-2,WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,PixelFormat.TRANSLUCENT);
        layout.gravity=Gravity.TOP|Gravity.LEFT;layout.x=Ui.dp(svc,12);layout.y=Ui.dp(svc,80);
        grip.setOnTouchListener(new View.OnTouchListener(){int ox,oy;float downX,downY;
            public boolean onTouch(View v,android.view.MotionEvent e){
                if(e.getActionMasked()==MotionEvent.ACTION_DOWN){ox=layout.x;oy=layout.y;downX=e.getRawX();downY=e.getRawY();return true;}
                if(e.getActionMasked()==MotionEvent.ACTION_MOVE){Rect bounds=wm.getMaximumWindowMetrics().getBounds();layout.x=Math.max(0,Math.min(bounds.width()-root.getWidth(),ox+(int)(e.getRawX()-downX)));layout.y=Math.max(0,Math.min(bounds.height()-root.getHeight(),oy+(int)(e.getRawY()-downY)));wm.updateViewLayout(root,layout);return true;}
                return true;
            }});
        actions=Ui.column(svc);root.addView(actions);
        small("Capture for editor",this::captureForEditor);
        attackButton=small("Choose saved attack",this::cycleAttack);
        playButton=small("Play selected once",this::play);
        small("Zoom out test",this::zoomTest);
        small("Pause playback",service::pausePlayback);
        small("Stop session",() -> {service.stopPlayback();service.stopService(new Intent(service,CaptureService.class));});
        small("Collapse / expand",() -> {boolean shown=actions.getChildAt(0).getVisibility()==View.VISIBLE;for(int i=0;i<actions.getChildCount()-2;i++)actions.getChildAt(i).setVisibility(shown?View.GONE:View.VISIBLE);});
        small("Hide tools",FloatingControls::hide);
        status=Ui.text(svc,"Ready",11,Color.WHITE);root.addView(status);
        wm.addView(root,layout);updateSelection();tick();
    }
    private Button small(String title,Runnable action){Button b=new Button(service);b.setText(title);b.setTextSize(11);b.setAllCaps(false);b.setMinHeight(0);b.setMinimumHeight(0);b.setPadding(5,0,5,0);b.setOnClickListener(v -> action.run());actions.addView(b,new LinearLayout.LayoutParams(-1,Ui.dp(service,34)));return b;}
    private List<AttackStore.Attack> attacks(){return AttackStore.load(service);}
    private void cycleAttack(){selected++;updateSelection();}
    private void updateSelection(){List<AttackStore.Attack> list=attacks();if(list.isEmpty()){selected=0;attackButton.setText("No saved attacks");}else{selected=Math.floorMod(selected,list.size());attackButton.setText("Attack: "+list.get(selected).name);}}
    private void tick(){
        if(current!=null&&MacroAccessibilityService.instance()==null){hide();return;}
        status.setText(SessionState.message);
        handler.postDelayed(this::tick,500);
    }
    private void play(){
        if(!notificationControlsReady())return;
        List<AttackStore.Attack> list=attacks();if(list.isEmpty()){SessionState.log("Capture a game image and save an attack first");return;}
        if(!MacroAccessibilityService.GAME_PACKAGE.equals(MacroAccessibilityService.foregroundPackage())){SessionState.log("Open Clash of Clans before game replay");return;}
        AttackStore.Attack a=list.get(Math.floorMod(selected,list.size()));
        Rect display=wm.getMaximumWindowMetrics().getBounds();Rect foreground=MacroAccessibilityService.foregroundBounds();
        if(!SessionState.captureReady||!a.matchesDisplay(display.width(),display.height())||SessionState.captureWidth!=display.width()||SessionState.captureHeight!=display.height()){
            SessionState.log("Screen size/capture changed — capture and calibrate again");return;
        }
        Rect crop=new Rect(a.viewport.left,a.viewport.top,a.viewport.left+a.viewport.width,a.viewport.top+a.viewport.height);
        if(foreground==null||!foreground.contains(crop)){SessionState.log("Game bounds changed — recalibrate the attack");return;}
        // A full hidden overlay cannot swallow a saved troop tap. Android's
        // capture notification keeps Pause/Stop available during playback.
        hideForPlayback();
        service.play(a.steps,a.viewport,MacroAccessibilityService.GAME_PACKAGE);
        handler.postDelayed(this::restoreAfterPlayback,300);
    }
    private boolean notificationControlsReady(){
        NotificationManager manager=service.getSystemService(NotificationManager.class);
        NotificationChannel channel=manager.getNotificationChannel("macro_capture");
        if(!manager.areNotificationsEnabled()||channel==null||channel.getImportance()==NotificationManager.IMPORTANCE_NONE){SessionState.log("Enable capture notifications so Pause/Stop is available during game playback");return false;}return true;
    }
    private void hideForPlayback(){root.setVisibility(View.INVISIBLE);layout.flags|=WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;wm.updateViewLayout(root,layout);}
    private void restoreAfterPlayback(){if(!service.isPlaybackIdle())handler.postDelayed(this::restoreAfterPlayback,100);else{layout.flags&=~WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;wm.updateViewLayout(root,layout);root.setVisibility(View.VISIBLE);}}
    private void zoomTest(){
        if(!notificationControlsReady())return;
        Rect bounds=MacroAccessibilityService.foregroundBounds();
        if(bounds==null||!MacroAccessibilityService.GAME_PACKAGE.equals(MacroAccessibilityService.foregroundPackage())){SessionState.log("Open Clash of Clans before the zoom test");return;}
        hideForPlayback();
        service.pinch(new com.macroribai.android.core.Viewport(bounds.left,bounds.top,bounds.width(),bounds.height()),true,MacroAccessibilityService.GAME_PACKAGE);
        handler.postDelayed(this::restoreAfterPlayback,300);
    }
    private void captureForEditor(){
        if(SessionState.running){SessionState.log("Stop playback before capturing for the editor");return;}
        if(!SessionState.captureReady||!MacroAccessibilityService.GAME_PACKAGE.equals(MacroAccessibilityService.foregroundPackage())){SessionState.log("Start capture, then open Clash of Clans first");return;}
        root.setVisibility(View.INVISIBLE);long hiddenAt=SystemClock.elapsedRealtime(),initialCount=SessionState.frameCount;handler.postDelayed(()->waitForCleanFrame(hiddenAt,initialCount,0),400);
    }
    private void waitForCleanFrame(long hiddenAt,long initialCount,int tries){
        if(!SessionState.captureReady||!MacroAccessibilityService.GAME_PACKAGE.equals(MacroAccessibilityService.foregroundPackage())){root.setVisibility(View.VISIBLE);SessionState.log("Capture cancelled: game is not visible");return;}
        if(SessionState.frameTimeMs<=hiddenAt||SessionState.frameCount<initialCount+2){if(tries<8){handler.postDelayed(()->waitForCleanFrame(hiddenAt,initialCount,tries+1),150);return;}root.setVisibility(View.VISIBLE);SessionState.log("No fresh screenshot — try capture again");return;}
        Bitmap frame=CaptureService.snapshot();root.setVisibility(View.VISIBLE);
        if(frame==null){SessionState.log("No screenshot available");return;}
        GameDraft.set(frame);hide();service.startActivity(new Intent(service,EditorActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }
}
