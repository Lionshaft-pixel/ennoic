package com.ennoic.app.reminders;
final class PreparedAudio {
    private static String id="";private static byte[] audio;private static long expires;
    static synchronized void put(String callId,byte[] bytes,long until){clear();if(bytes!=null&&bytes.length<=800000){id=callId;audio=bytes;expires=until;}}
    static synchronized byte[] take(String callId,long now){byte[] result=callId.equals(id)&&now<expires?audio:null;clear();return result;}
    static synchronized void clear(){id="";audio=null;expires=0;}
}
